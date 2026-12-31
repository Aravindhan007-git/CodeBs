from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO, Annotated

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from codebs.config import Settings, get_settings
from codebs.ingestion.archive import (
    ArchiveLimitError,
    InvalidArchiveError,
    UnsafeArchiveError,
)
from codebs.ingestion.github import (
    GitHubDownloadLimitError,
    GitHubRepoNotFoundError,
    GitHubUpstreamError,
    InvalidGitHubUrlError,
    inspect_github_repo,
)
from codebs.ingestion.service import RepoInspection, inspect_zip_archive

router = APIRouter(prefix="/repos", tags=["repos"])

_UPLOAD_CHUNK_SIZE = 64 * 1024


class IncludedFileResponse(BaseModel):
    path: str
    language: str
    size_bytes: int


class RepoUploadResponse(BaseModel):
    source_name: str
    unwrapped_root: str | None
    extracted_files: int
    total_bytes: int
    included_count: int
    skipped_count: int
    languages: dict[str, int]
    skip_reasons: dict[str, int]
    files: list[IncludedFileResponse]


class GitHubRepoRequest(BaseModel):
    url: str
    ref: str | None = None


def get_http_client() -> Iterator[httpx.Client]:
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        yield client


def _copy_bounded(src: IO[bytes], dst: IO[bytes], max_bytes: int) -> int:
    total_read = 0
    while True:
        chunk = src.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded file exceeds maximum size of {max_bytes} bytes.",
            )
        dst.write(chunk)
    return total_read


def _to_response(source_name: str, inspection: RepoInspection) -> RepoUploadResponse:
    return RepoUploadResponse(
        source_name=source_name,
        unwrapped_root=inspection.extract.unwrapped_root,
        extracted_files=inspection.extract.extracted_files,
        total_bytes=inspection.extract.total_bytes,
        included_count=inspection.walk.included_count,
        skipped_count=inspection.walk.skipped_count,
        languages=inspection.languages,
        skip_reasons=inspection.skip_reasons,
        files=[
            IncludedFileResponse(
                path=record.path,
                language=record.language or "unknown",
                size_bytes=record.size_bytes or 0,
            )
            for record in inspection.included_files
        ],
    )


@router.post("/upload", response_model=RepoUploadResponse)
def upload_repository(
    file: Annotated[UploadFile, File()],
    settings: Settings = Depends(get_settings),
) -> RepoUploadResponse:
    source_name = Path(file.filename or "repository.zip").name

    with TemporaryFile() as buffer:
        total_read = _copy_bounded(file.file, buffer, settings.max_upload_bytes)
        if total_read == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )
        buffer.seek(0)
        try:
            inspection = inspect_zip_archive(buffer)
        except (InvalidArchiveError, UnsafeArchiveError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except ArchiveLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=str(exc),
            ) from exc

    return _to_response(source_name, inspection)


@router.post("/github", response_model=RepoUploadResponse)
def import_github_repository(
    payload: GitHubRepoRequest,
    settings: Settings = Depends(get_settings),
    http_client: httpx.Client = Depends(get_http_client),
) -> RepoUploadResponse:
    try:
        repo_ref, inspection = inspect_github_repo(
            payload.url,
            ref=payload.ref,
            max_bytes=settings.max_upload_bytes,
            client=http_client,
        )
    except (InvalidGitHubUrlError, InvalidArchiveError, UnsafeArchiveError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except GitHubRepoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (GitHubDownloadLimitError, ArchiveLimitError) as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except GitHubUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return _to_response(repo_ref.full_name, inspection)
