"""Validate GitHub repository URLs and download their source archives."""

import re
from dataclasses import dataclass
from tempfile import TemporaryFile
from urllib.parse import quote, urlparse

import httpx

from codebs.ingestion.service import RepoInspection, inspect_zip_archive

_VALID_SLUG = re.compile(r"^[A-Za-z0-9._-]+$")
_VALID_REF = re.compile(r"^[A-Za-z0-9._/-]+$")
_ALLOWED_HOSTS = frozenset({"github.com", "www.github.com"})
_DOWNLOAD_CHUNK_SIZE = 64 * 1024


class GitHubImportError(ValueError):
    """Base error for importing a GitHub repository."""


class InvalidGitHubUrlError(GitHubImportError):
    """Raised when a GitHub repository URL or ref is invalid or unsafe."""


class GitHubRepoNotFoundError(GitHubImportError):
    """Raised when the requested GitHub repository or ref does not exist."""


class GitHubDownloadLimitError(GitHubImportError):
    """Raised when the downloaded archive exceeds the allowed byte limit."""


class GitHubUpstreamError(GitHubImportError):
    """Raised when GitHub returns an unexpected error or cannot be reached."""


@dataclass(frozen=True)
class GitHubRepoRef:
    """Validated owner, repository name, and optional git ref."""

    owner: str
    repo: str
    ref: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def zipball_url(self) -> str:
        base = f"https://api.github.com/repos/{self.owner}/{self.repo}/zipball"
        if self.ref:
            return f"{base}/{quote(self.ref, safe='')}"
        return base


def parse_github_repo_url(url: str, ref: str | None = None) -> GitHubRepoRef:
    """Parse and strictly validate a public ``https://github.com/owner/repo`` URL."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise InvalidGitHubUrlError("Only https://github.com repository URLs are supported.")
    if parsed.username or parsed.password:
        raise InvalidGitHubUrlError("Repository URL must not contain credentials.")
    if (parsed.hostname or "").lower() not in _ALLOWED_HOSTS:
        raise InvalidGitHubUrlError("Only github.com repository URLs are supported.")
    if parsed.port is not None:
        raise InvalidGitHubUrlError("Custom ports are not allowed in repository URLs.")

    segments = [part for part in parsed.path.split("/") if part]
    if len(segments) != 2:
        raise InvalidGitHubUrlError(
            "Expected a GitHub repository URL in the form https://github.com/owner/repo."
        )

    owner = segments[0]
    repo = segments[1].removesuffix(".git")

    for label, value in (("owner", owner), ("repo", repo)):
        if value in (".", "..") or not _VALID_SLUG.match(value):
            raise InvalidGitHubUrlError(f"Invalid GitHub {label} name: {value!r}")

    cleaned_ref: str | None = None
    if ref is not None:
        stripped_ref = ref.strip()
        if stripped_ref:
            if ".." in stripped_ref or stripped_ref.startswith("/") or not _VALID_REF.match(stripped_ref):
                raise InvalidGitHubUrlError(f"Invalid git ref: {ref!r}")
            cleaned_ref = stripped_ref

    return GitHubRepoRef(owner=owner, repo=repo, ref=cleaned_ref)


def inspect_github_repo(
    url: str,
    *,
    ref: str | None = None,
    max_bytes: int,
    client: httpx.Client,
) -> tuple[GitHubRepoRef, RepoInspection]:
    """Download a GitHub repository zipball within ``max_bytes`` and inspect it."""
    repo_ref = parse_github_repo_url(url, ref=ref)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "CodeBs",
    }

    with TemporaryFile() as buffer:
        try:
            with client.stream("GET", repo_ref.zipball_url, headers=headers) as response:
                if response.status_code == 404:
                    raise GitHubRepoNotFoundError(
                        f"GitHub repository {repo_ref.full_name!r} was not found."
                    )
                if response.status_code >= 400:
                    raise GitHubUpstreamError(
                        f"GitHub returned HTTP {response.status_code} while fetching archive."
                    )

                content_length = response.headers.get("content-length")
                if (
                    content_length is not None
                    and content_length.isdigit()
                    and int(content_length) > max_bytes
                ):
                    raise GitHubDownloadLimitError(
                        f"Archive exceeds maximum size of {max_bytes} bytes."
                    )

                total_read = 0
                for chunk in response.iter_bytes(chunk_size=_DOWNLOAD_CHUNK_SIZE):
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        raise GitHubDownloadLimitError(
                            f"Archive exceeds maximum size of {max_bytes} bytes."
                        )
                    buffer.write(chunk)
        except httpx.HTTPError as exc:
            raise GitHubUpstreamError(
                f"Failed to download archive from GitHub: {exc}"
            ) from exc

        buffer.seek(0)
        inspection = inspect_zip_archive(buffer)

    return repo_ref, inspection
