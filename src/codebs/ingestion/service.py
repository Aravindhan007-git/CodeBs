"""Shared repository ingestion pipeline."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO

from codebs.ingestion.archive import ArchiveConfig, ExtractResult, extract_zip
from codebs.ingestion.models import EntryStatus, FileRecord, WalkConfig, WalkResult
from codebs.ingestion.walker import walk_repository
from codebs.rag.chunker import ChunkConfig, CodeChunk, chunk_repository


@dataclass(frozen=True)
class RepoInspection:
    """Combined extraction, repository walk, and chunking summary."""

    extract: ExtractResult
    walk: WalkResult
    included_files: tuple[FileRecord, ...]
    languages: dict[str, int]
    skip_reasons: dict[str, int]
    chunks: tuple[CodeChunk, ...] = ()


def inspect_zip_archive(
    source: Path | str | IO[bytes],
    *,
    archive_config: ArchiveConfig | None = None,
    walk_config: WalkConfig | None = None,
    chunk_config: ChunkConfig | None = None,
) -> RepoInspection:
    """Extract a ZIP archive into a temporary directory, walk, and chunk its files."""
    with TemporaryDirectory(prefix="codebs-") as tmp_dir:
        repo_dir = Path(tmp_dir) / "repo"
        extract_result = extract_zip(source, repo_dir, archive_config)
        walk_result = walk_repository(repo_dir, walk_config)
        chunks = chunk_repository(repo_dir, walk_result, chunk_config)

    included: list[FileRecord] = []
    language_counts: Counter[str] = Counter()
    skip_counts: Counter[str] = Counter()

    for record in walk_result.records:
        if record.status is EntryStatus.INCLUDED:
            included.append(record)
            language_counts[record.language or "unknown"] += 1
        elif record.skip_reason is not None:
            skip_counts[record.skip_reason.value] += 1

    return RepoInspection(
        extract=extract_result,
        walk=walk_result,
        included_files=tuple(included),
        languages=dict(sorted(language_counts.items())),
        skip_reasons=dict(sorted(skip_counts.items())),
        chunks=chunks,
    )
