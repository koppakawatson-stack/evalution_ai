"""GitHub URL parser and SSRF security validator.

Strictly validates repository URL shapes, prevents SSRF, embedded credentials,
and arbitrary external host manipulation.
"""

import re
from urllib.parse import urlparse
from typing import Tuple


class GitHubUrlValidationError(ValueError):
    """Raised when repository URL is malformed, invalid domain, or SSRF attempt."""
    pass


GITHUB_URL_REGEX = re.compile(
    r"^https://github\.com/(?P<owner>[a-zA-Z0-9_\-\.]+)/(?P<repo>[a-zA-Z0-9_\-\.]+)/?$"
)


def validate_and_parse_github_url(url: str) -> Tuple[str, str, str]:
    """Validates GitHub URL and extracts (owner, repo, normalized_url).

    Rejects:
    - Non-HTTPS or non-github.com domains
    - URLs with embedded credentials (e.g. https://user:pass@github.com/...)
    - Trailing tree/blob/commit paths (e.g. /tree/main)
    - IP addresses / SSRF attempts
    - Empty owner or repo names
    """
    if not url or not isinstance(url, str):
        raise GitHubUrlValidationError("GitHub URL must be a non-empty string")

    url = url.strip()

    try:
        parsed = urlparse(url)
    except Exception as e:
        raise GitHubUrlValidationError(f"Invalid URL structure: {e}")

    # Must be HTTPS
    if parsed.scheme.lower() != "https":
        raise GitHubUrlValidationError("Repository URL must use https scheme")

    # Reject embedded userinfo (credentials)
    if parsed.username or parsed.password:
        raise GitHubUrlValidationError("Embedded credentials in GitHub URL are strictly forbidden")

    # Reject port specification
    if parsed.port:
        raise GitHubUrlValidationError("Custom ports in repository URL are forbidden")

    # Hostname must be strictly github.com
    hostname = (parsed.hostname or "").lower()
    if hostname != "github.com":
        raise GitHubUrlValidationError(f"Domain '{hostname}' is not supported. Must be github.com")

    # Check path with strict regex
    match = GITHUB_URL_REGEX.match(url)
    if not match:
        raise GitHubUrlValidationError(
            "Invalid GitHub repository URL format. Expected: https://github.com/owner/repository"
        )

    owner = match.group("owner")
    repo = match.group("repo")

    # Remove any trailing .git if present
    if repo.endswith(".git"):
        repo = repo[:-4]

    if not owner or not repo:
        raise GitHubUrlValidationError("Repository owner and name must not be empty")

    normalized_url = f"https://github.com/{owner}/{repo}"
    return owner, repo, normalized_url

