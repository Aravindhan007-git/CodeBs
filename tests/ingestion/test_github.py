import pytest

from codebs.ingestion.github import InvalidGitHubUrlError, parse_github_repo_url


def test_parses_standard_github_url():
    ref = parse_github_repo_url("https://github.com/Aravindhan007-git/CodeBs")

    assert ref.owner == "Aravindhan007-git"
    assert ref.repo == "CodeBs"
    assert ref.full_name == "Aravindhan007-git/CodeBs"
    assert ref.zipball_url == "https://api.github.com/repos/Aravindhan007-git/CodeBs/zipball"


def test_strips_git_suffix_and_trailing_slash():
    ref = parse_github_repo_url("https://www.github.com/owner/repo.git/", ref="main")

    assert ref.owner == "owner"
    assert ref.repo == "repo"
    assert ref.zipball_url == "https://api.github.com/repos/owner/repo/zipball/main"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://github.com/owner/repo",
        "https://evil.com/owner/repo",
        "https://127.0.0.1/owner/repo",
        "https://user:pass@github.com/owner/repo",
        "https://github.com:8443/owner/repo",
        "https://github.com/only-owner",
        "https://github.com/owner/repo/tree/main",
        "https://github.com/../repo",
    ],
)
def test_rejects_unsafe_or_invalid_github_urls(bad_url):
    with pytest.raises(InvalidGitHubUrlError):
        parse_github_repo_url(bad_url)


@pytest.mark.parametrize("bad_ref", ["../main", "/main", "bad ref"])
def test_rejects_invalid_refs(bad_ref):
    with pytest.raises(InvalidGitHubUrlError):
        parse_github_repo_url("https://github.com/owner/repo", ref=bad_ref)
