from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO, Annotated

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field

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
from codebs.rag.llm import LLMClient, LLMUpstreamError, OpenAICompatibleClient
from codebs.rag.prompt import build_rag_prompt
from codebs.rag.store import IndexedRepo, RepoStore

router = APIRouter(prefix="/repos", tags=["repos"])

_UPLOAD_CHUNK_SIZE = 64 * 1024


class IncludedFileResponse(BaseModel):
    path: str
    language: str
    size_bytes: int


class RepoUploadResponse(BaseModel):
    repo_id: str
    source_name: str
    unwrapped_root: str | None
    extracted_files: int
    total_bytes: int
    included_count: int
    skipped_count: int
    chunk_count: int
    languages: dict[str, int]
    skip_reasons: dict[str, int]
    files: list[IncludedFileResponse]


class GitHubRepoRequest(BaseModel):
    url: str
    ref: str | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchResultItem(BaseModel):
    path: str
    language: str
    start_line: int
    end_line: int
    score: float
    content: str


class SearchResponse(BaseModel):
    repo_id: str
    query: str
    results: list[SearchResultItem]


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class CitationItem(BaseModel):
    path: str
    language: str
    start_line: int
    end_line: int
    score: float


class AskResponse(BaseModel):
    repo_id: str
    question: str
    answer: str
    citations: list[CitationItem]


def get_http_client() -> Iterator[httpx.Client]:
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        yield client


def get_repo_store(request: Request) -> RepoStore:
    return request.app.state.repo_store


def get_llm_client(settings: Settings = Depends(get_settings)) -> LLMClient:
    if not settings.llm_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM is not configured. Set LLM_API_KEY to enable /ask.",
        )
    return OpenAICompatibleClient(
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        base_url=settings.llm_base_url,
    )


def _get_indexed_repo_or_404(repo_id: str, store: RepoStore) -> IndexedRepo:
    record = store.get(repo_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository {repo_id!r} was not found.",
        )
    return record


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


def _to_response(indexed: IndexedRepo) -> RepoUploadResponse:
    inspection: RepoInspection = indexed.inspection
    return RepoUploadResponse(
        repo_id=indexed.repo_id,
        source_name=indexed.source_name,
        unwrapped_root=inspection.extract.unwrapped_root,
        extracted_files=inspection.extract.extracted_files,
        total_bytes=inspection.extract.total_bytes,
        included_count=inspection.walk.included_count,
        skipped_count=inspection.walk.skipped_count,
        chunk_count=len(inspection.chunks),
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
    store: RepoStore = Depends(get_repo_store),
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

    indexed = store.add(source_name, inspection)
    return _to_response(indexed)


@router.post("/github", response_model=RepoUploadResponse)
def import_github_repository(
    payload: GitHubRepoRequest,
    settings: Settings = Depends(get_settings),
    http_client: httpx.Client = Depends(get_http_client),
    store: RepoStore = Depends(get_repo_store),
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

    indexed = store.add(repo_ref.full_name, inspection)
    return _to_response(indexed)


@router.post("/{repo_id}/search", response_model=SearchResponse)
def search_repository(
    repo_id: str,
    payload: SearchRequest,
    store: RepoStore = Depends(get_repo_store),
) -> SearchResponse:
    cleaned_query = payload.query.strip()
    if not cleaned_query:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query must not be empty.",
        )

    indexed = _get_indexed_repo_or_404(repo_id, store)
    hits = indexed.retriever.retrieve(cleaned_query, top_k=payload.top_k)

    return SearchResponse(
        repo_id=indexed.repo_id,
        query=cleaned_query,
        results=[
            SearchResultItem(
                path=item.chunk.path,
                language=item.chunk.language,
                start_line=item.chunk.start_line,
                end_line=item.chunk.end_line,
                score=round(item.score, 4),
                content=item.chunk.content,
            )
            for item in hits
        ],
    )


@router.post("/{repo_id}/ask", response_model=AskResponse)
def ask_repository(
    repo_id: str,
    payload: AskRequest,
    store: RepoStore = Depends(get_repo_store),
    llm_client: LLMClient = Depends(get_llm_client),
) -> AskResponse:
    cleaned_question = payload.question.strip()
    if not cleaned_question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question must not be empty.",
        )

    indexed = _get_indexed_repo_or_404(repo_id, store)
    hits = indexed.retriever.retrieve(cleaned_question, top_k=payload.top_k)
    prompt = build_rag_prompt(cleaned_question, hits)

    try:
        answer = llm_client.generate(system=prompt.system, user=prompt.user)
    except LLMUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return AskResponse(
        repo_id=indexed.repo_id,
        question=cleaned_question,
        answer=answer,
        citations=[
            CitationItem(
                path=item.chunk.path,
                language=item.chunk.language,
                start_line=item.chunk.start_line,
                end_line=item.chunk.end_line,
                score=round(item.score, 4),
            )
            for item in prompt.included_chunks
        ],
    )
