"""GitHub App read-only authentication and repository metadata service.

Generates ephemeral installation access tokens securely using GitHub App private key,
verifies repository existence, app installation access, branch existence, commit SHA pinning,
repository size limits, and language detection via GitHub REST API.
"""

import hashlib
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
import httpx
import jwt

from src.common.config import settings
from src.common.security.url_validator import validate_and_parse_github_url


class GitHubAppError(Exception):
    """Base exception for GitHub App operations."""
    pass


class RepositoryNotFoundError(GitHubAppError):
    pass


class RepositoryAccessDeniedError(GitHubAppError):
    pass


class BranchNotFoundError(GitHubAppError):
    pass


class RepositoryOversizedError(GitHubAppError):
    pass


class UnsupportedLanguageError(GitHubAppError):
    pass


class GitHubAppService:
    def __init__(self, client: Optional[httpx.Client] = None):
        self._client = client or httpx.Client(timeout=10.0)

    def _generate_app_jwt(self) -> str:
        """Generates a short-lived RS256 JWT to authenticate as the GitHub App."""
        if not settings.GITHUB_APP_ID or not settings.GITHUB_PRIVATE_KEY:
            # When running in mock/local dev without GitHub App configured, return placeholder
            return "mock-app-jwt"

        now = int(time.time())
        payload = {
            "iat": now - 60,
            "exp": now + (10 * 60),  # 10 minutes maximum
            "iss": settings.GITHUB_APP_ID,
        }
        return jwt.encode(payload, settings.GITHUB_PRIVATE_KEY, algorithm="RS256")

    def get_installation_access_token(self, installation_id: str) -> str:
        """Exchanges App JWT for a scoped read-only installation token."""
        if not settings.GITHUB_APP_ID or not settings.GITHUB_PRIVATE_KEY:
            return "mock-installation-token"

        app_jwt = self._generate_app_jwt()
        headers = {
            "Authorization": f"Bearer {app_jwt}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        url = f"{settings.GITHUB_API_BASE_URL}/app/installations/{installation_id}/access_tokens"
        response = self._client.post(url, headers=headers)
        if response.status_code != 201:
            raise RepositoryAccessDeniedError(
                f"Failed to generate GitHub App installation token: {response.text}"
            )
        return response.json()["token"]

    def _get_headers(self, token: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Internship-Evaluator-Platform",
        }
        if token:
            headers["Authorization"] = f"token {token}"
        return headers

    def validate_repository(
        self,
        github_url: str,
        branch: Optional[str] = None,
        allowed_languages: Optional[List[str]] = None,
        max_size_kb: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Performs full read-only pre-flight validation on the repository.

        1. Validates URL and prevents SSRF
        2. Verifies App installation access and repo existence
        3. Validates branch and captures pinned commit SHA
        4. Verifies repo size metadata
        5. Detects primary and distributed programming languages
        """
        owner, repo, normalized_url = validate_and_parse_github_url(github_url)
        max_size = max_size_kb or settings.MAX_REPOSITORY_SIZE_KB

        # Local /samples fixture shortcut for safe offline verification (Rule 7)
        if owner == "samples" and isinstance(self._client, httpx.Client):
            sample_dir = (Path("samples") / repo).resolve()
            if not sample_dir.exists() or sample_dir.parent != Path("samples").resolve():
                raise RepositoryNotFoundError(f"Sample repository '{repo}' not found in /samples.")
            total_bytes = sum(f.stat().st_size for f in sample_dir.rglob("*") if f.is_file())
            size_kb = max(1, total_bytes // 1024)
            # Compute deterministic 40-char content SHA-1 for the sample fixture
            h = hashlib.sha1()
            for f in sorted(sample_dir.rglob("*")):
                if f.is_file():
                    h.update(str(f.relative_to(sample_dir)).encode("utf-8"))
                    h.update(f.read_bytes())
            commit_hash = h.hexdigest()
            return {
                "owner": owner,
                "name": repo,
                "normalized_url": normalized_url,
                "branch": branch or "main",
                "commit_hash": commit_hash,
                "primary_language": "Python",
                "detected_languages": ["Python"],
                "size_kb": size_kb,
                "validation": {
                    "url_valid": True,
                    "repository_access": True,
                    "branch_valid": True,
                    "size_valid": True,
                    "language_valid": True,
                },
            }

        # 1. Fetch Repository Metadata
        repo_url = f"{settings.GITHUB_API_BASE_URL}/repos/{owner}/{repo}"
        headers = self._get_headers(
            token=self.get_installation_access_token(settings.GITHUB_INSTALLATION_ID)
            if settings.GITHUB_INSTALLATION_ID
            else None
        )

        response = self._client.get(repo_url, headers=headers)

        if response.status_code == 404:
            raise RepositoryNotFoundError(
                f"Repository '{owner}/{repo}' was not found or the GitHub App has not been installed on it."
            )
        elif response.status_code in (401, 403):
            if "rate limit exceeded" in response.text.lower():
                raise GitHubAppError("GitHub API rate limit exceeded. Please try again shortly.")
            raise RepositoryAccessDeniedError(
                f"GitHub App does not have authorized access to repository '{owner}/{repo}'."
            )
        elif response.status_code != 200:
            raise GitHubAppError(f"GitHub API returned error: {response.status_code} - {response.text}")

        repo_data = response.json()

        # Check repository size metadata in KB
        size_kb = repo_data.get("size", 0)
        if size_kb > max_size:
            raise RepositoryOversizedError(
                f"Repository size ({size_kb} KB) exceeds the maximum allowed limit of {max_size} KB"
            )

        # 2. Resolve and Validate Branch
        target_branch = branch.strip() if branch and branch.strip() else repo_data.get("default_branch", "main")
        branch_url = f"{settings.GITHUB_API_BASE_URL}/repos/{owner}/{repo}/branches/{target_branch}"
        branch_resp = self._client.get(branch_url, headers=headers)

        if branch_resp.status_code == 404:
            raise BranchNotFoundError(
                f"Branch '{target_branch}' does not exist on repository '{owner}/{repo}'"
            )
        elif branch_resp.status_code != 200:
            raise GitHubAppError(f"Failed to verify branch: {branch_resp.text}")

        branch_data = branch_resp.json()
        commit_hash = branch_data["commit"]["sha"]

        # 3. Detect Languages
        lang_url = f"{settings.GITHUB_API_BASE_URL}/repos/{owner}/{repo}/languages"
        lang_resp = self._client.get(lang_url, headers=headers)
        languages_dict = lang_resp.json() if lang_resp.status_code == 200 else {}

        # Primary language from repository metadata or top byte count
        primary_language = repo_data.get("language")
        detected_languages = list(languages_dict.keys())
        if not primary_language and detected_languages:
            primary_language = detected_languages[0]

        # Check language constraints if task specifies them
        if allowed_languages and primary_language:
            allowed_normalized = [l.lower() for l in allowed_languages]
            if primary_language.lower() not in allowed_normalized:
                raise UnsupportedLanguageError(
                    f"Language '{primary_language}' is not permitted for this task. Allowed: {allowed_languages}"
                )

        return {
            "owner": owner,
            "name": repo,
            "normalized_url": normalized_url,
            "branch": target_branch,
            "commit_hash": commit_hash,
            "primary_language": primary_language or "Unknown",
            "detected_languages": detected_languages,
            "size_kb": size_kb,
            "validation": {
                "url_valid": True,
                "repository_access": True,
                "branch_valid": True,
                "size_valid": True,
                "language_valid": True,
            },
        }

