"""Split repository source files into line-bounded chunks with provenance."""

from dataclasses import dataclass
from pathlib import Path

from codebs.ingestion.models import EntryKind, EntryStatus, WalkResult
from codebs.ingestion.rules import UNKNOWN_LANGUAGE

DEFAULT_MAX_CHUNK_CHARS = 1_500
DEFAULT_OVERLAP_LINES = 5


@dataclass(frozen=True)
class ChunkConfig:
    """Settings that control how source files are split into chunks."""

    max_chars: int = DEFAULT_MAX_CHUNK_CHARS
    overlap_lines: int = DEFAULT_OVERLAP_LINES

    def __post_init__(self) -> None:
        if self.max_chars <= 0:
            raise ValueError(f"max_chars must be positive, got {self.max_chars}.")
        if self.overlap_lines < 0:
            raise ValueError(
                f"overlap_lines must be non-negative, got {self.overlap_lines}."
            )


@dataclass(frozen=True)
class CodeChunk:
    """One contiguous slice of a source file with 1-based line coordinates."""

    path: str
    language: str
    start_line: int
    end_line: int
    chunk_index: int
    content: str


def chunk_text(
    text: str,
    *,
    path: str,
    language: str = UNKNOWN_LANGUAGE,
    config: ChunkConfig | None = None,
) -> tuple[CodeChunk, ...]:
    """Split ``text`` into line-aligned chunks with optional line overlap."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        return ()

    settings = config or ChunkConfig()
    lines = normalized.splitlines(keepends=True)
    chunks: list[CodeChunk] = []

    start = 0
    chunk_index = 0
    total_lines = len(lines)

    while start < total_lines:
        end = start
        char_count = 0
        while end < total_lines:
            line_len = len(lines[end])
            if end > start and char_count + line_len > settings.max_chars:
                break
            char_count += line_len
            end += 1

        chunks.append(
            CodeChunk(
                path=path,
                language=language,
                start_line=start + 1,
                end_line=end,
                chunk_index=chunk_index,
                content="".join(lines[start:end]),
            )
        )
        chunk_index += 1

        if end >= total_lines:
            break

        start = max(start + 1, end - settings.overlap_lines)

    return tuple(chunks)


def chunk_repository(
    root: Path,
    walk_result: WalkResult,
    config: ChunkConfig | None = None,
) -> tuple[CodeChunk, ...]:
    """Chunk every included file from ``walk_result`` under ``root``."""
    settings = config or ChunkConfig()
    root_path = Path(root)
    chunks: list[CodeChunk] = []

    for record in walk_result.records:
        if record.status is not EntryStatus.INCLUDED or record.kind is not EntryKind.FILE:
            continue
        file_path = root_path / record.path
        text = file_path.read_bytes().decode("utf-8", errors="replace")
        chunks.extend(
            chunk_text(
                text,
                path=record.path,
                language=record.language or UNKNOWN_LANGUAGE,
                config=settings,
            )
        )

    return tuple(chunks)
