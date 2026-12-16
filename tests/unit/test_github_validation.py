import pytest
from src.common.security.url_validator import (
    validate_and_parse_github_url,
    GitHubUrlValidationError,
)
from src.services.github_app import (
    GitHubAppService,
    RepositoryNotFoundError,
    RepositoryAccessDeniedError,
    BranchNotFoundError,
    RepositoryOversizedError,
    UnsupportedLanguageError,
    GitHubAppError,
)


class MockHTTPResponse:
    def __init__(self, status_code: int, json_data: dict, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text or str(json_data)

    def json(self):
        return self._json_data


class MockHTTPClient:
    def __init__(self, route_handlers):
        self.route_handlers = route_handlers

    def get(self, url: str, headers: dict = None):
        for pattern, response in self.route_handlers.items():
            if pattern in url:
                return response
        return MockHTTPResponse(404, {"message": "Not Found"})

    def post(self, url: str, headers: dict = None):
        return MockHTTPResponse(201, {"token": "ephemeral-token"})


def test_url_validator_valid():
    owner, repo, norm = validate_and_parse_github_url("https://github.com/octocat/Hello-World")
    assert owner == "octocat"
    assert repo == "Hello-World"
    assert norm == "https://github.com/octocat/Hello-World"


def test_url_validator_with_dot_git():
    owner, repo, norm = validate_and_parse_github_url("https://github.com/octocat/Hello-World.git")
    assert owner == "octocat"
    assert repo == "Hello-World"
    assert norm == "https://github.com/octocat/Hello-World"


@pytest.mark.parametrize(
    "invalid_url",
    [
        "http://github.com/octocat/repo",  # Non-HTTPS
        "https://example.com/octocat/repo",  # Wrong domain
        "https://github.com/",  # Missing repo/owner
        "https://github.com/octocat",  # Missing repo
        "https://user:password@github.com/octocat/repo",  # Embedded credentials
        "https://github.com/octocat/repo/tree/main",  # Subtree path
        "https://github.com/octocat/repo:8080",  # Custom port
    ],
)
def test_url_validator_invalid(invalid_url):
    with pytest.raises(GitHubUrlValidationError):
        validate_and_parse_github_url(invalid_url)


def test_github_service_success():
    client = MockHTTPClient({
        "/repos/octocat/Hello-World/branches/main": MockHTTPResponse(
            200, {"commit": {"sha": "6dcb09b5b57875f334f61aebed695e2e4193db5e"}}
        ),
        "/repos/octocat/Hello-World/languages": MockHTTPResponse(
            200, {"Python": 12000, "JavaScript": 4000}
        ),
        "/repos/octocat/Hello-World": MockHTTPResponse(
            200, {"size": 2048, "default_branch": "main", "language": "Python"}
        ),
    })
    service = GitHubAppService(client=client)
    res = service.validate_repository("https://github.com/octocat/Hello-World", branch="main")

    assert res["owner"] == "octocat"
    assert res["name"] == "Hello-World"
    assert res["commit_hash"] == "6dcb09b5b57875f334f61aebed695e2e4193db5e"
    assert res["primary_language"] == "Python"
    assert res["size_kb"] == 2048
    assert res["validation"]["url_valid"] is True


def test_github_service_repo_not_found():
    client = MockHTTPClient({
        "/repos/octocat/NonExistent": MockHTTPResponse(404, {"message": "Not Found"})
    })
    service = GitHubAppService(client=client)
    with pytest.raises(RepositoryNotFoundError):
        service.validate_repository("https://github.com/octocat/NonExistent")


def test_github_service_access_denied():
    client = MockHTTPClient({
        "/repos/octocat/PrivateRepo": MockHTTPResponse(403, {"message": "Resource not accessible by integration"})
    })
    service = GitHubAppService(client=client)
    with pytest.raises(RepositoryAccessDeniedError):
        service.validate_repository("https://github.com/octocat/PrivateRepo")


def test_github_service_branch_not_found():
    client = MockHTTPClient({
        "/repos/octocat/Hello-World/branches/missing-branch": MockHTTPResponse(404, {"message": "Branch not found"}),
        "/repos/octocat/Hello-World": MockHTTPResponse(200, {"size": 100, "default_branch": "main"}),
    })
    service = GitHubAppService(client=client)
    with pytest.raises(BranchNotFoundError):
        service.validate_repository("https://github.com/octocat/Hello-World", branch="missing-branch")


def test_github_service_oversized_repo():
    client = MockHTTPClient({
        "/repos/octocat/HugeRepo": MockHTTPResponse(200, {"size": 500000, "default_branch": "main"})
    })
    service = GitHubAppService(client=client)
    with pytest.raises(RepositoryOversizedError):
        service.validate_repository("https://github.com/octocat/HugeRepo", max_size_kb=102400)


def test_github_service_unsupported_language():
    client = MockHTTPClient({
        "/repos/octocat/RubyRepo/branches/main": MockHTTPResponse(200, {"commit": {"sha": "abc1234"}}),
        "/repos/octocat/RubyRepo/languages": MockHTTPResponse(200, {"Ruby": 5000}),
        "/repos/octocat/RubyRepo": MockHTTPResponse(200, {"size": 100, "default_branch": "main", "language": "Ruby"}),
    })
    service = GitHubAppService(client=client)
    with pytest.raises(UnsupportedLanguageError):
        service.validate_repository(
            "https://github.com/octocat/RubyRepo",
            allowed_languages=["Python", "JavaScript"],
        )


def test_github_service_rate_limit_exceeded():
    client = MockHTTPClient({
        "/repos/octocat/Repo": MockHTTPResponse(403, {"message": "API rate limit exceeded"}, text="rate limit exceeded")
    })
    service = GitHubAppService(client=client)
    with pytest.raises(GitHubAppError, match="rate limit"):
        service.validate_repository("https://github.com/octocat/Repo")

