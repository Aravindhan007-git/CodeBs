"""Safely extract uploaded repository ZIP archives."""

import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO

DEFAULT_MAX_FILES = 10_000
DEFAULT_MAX_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MiB
DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_MAX_COMPRESSION_RATIO = 100.0
DEFAULT_CHUNK_SIZE = 64 * 1024  # 64 KiB
_RATIO_CHECK_MIN_BYTES = 1024 * 1024  # 1 MiB


class ArchiveError(ValueError):
    """Base error for rejected or unreadable ZIP archives."""


class InvalidArchiveError(ArchiveError):
    """Raised when the input is not a valid ZIP archive."""


class UnsafeArchiveError(ArchiveError):
    """Raised when an archive contains unsafe paths or symlinks."""


class ArchiveLimitError(ArchiveError):
    """Raised when an archive exceeds size, count, or ratio limits."""


@dataclass(frozen=True)
class ArchiveConfig:
    """Safety limits and behavior for ZIP extraction."""

    max_files: int = DEFAULT_MAX_FILES
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO
    unwrap_single_root: bool = True
    chunk_size: int = DEFAULT_CHUNK_SIZE

    def __post_init__(self) -> None:
        for field_name in (
            "max_files",
            "max_total_bytes",
            "max_file_bytes",
            "max_compression_ratio",
            "chunk_size",
        ):
            value = getattr(self, field_name)
            if value <= 0:
                raise ValueError(f"{field_name} must be positive, got {value}.")


@dataclass(frozen=True)
class ExtractResult:
    """Summary of a completed archive extraction."""

    root: Path
    extracted_files: int
    total_bytes: int
    unwrapped_root: str | None = None


def extract_zip(
    source: Path | str | IO[bytes],
    destination: Path,
    config: ArchiveConfig | None = None,
) -> ExtractResult:
    """Safely extract a ZIP archive into ``destination``."""
    settings = config or ArchiveConfig()
    dest_root = Path(destination)
    dest_root.mkdir(parents=True, exist_ok=True)
    resolved_root = dest_root.resolve()

    try:
        with zipfile.ZipFile(source, "r") as zf:
            infos = zf.infolist()
            validated = [_validate_entry(info) for info in infos]
            unwrap_prefix = (
                _detect_single_root(validated) if settings.unwrap_single_root else None
            )

            extracted_files = 0
            total_bytes = 0

            for info, parts in validated:
                relative_parts = parts[1:] if unwrap_prefix is not None else parts
                if not relative_parts:
                    continue

                if info.is_dir():
                    target_dir = _safe_target(resolved_root, relative_parts)
                    target_dir.mkdir(parents=True, exist_ok=True)
                    continue

                extracted_files += 1
                if extracted_files > settings.max_files:
                    raise ArchiveLimitError(
                        f"Archive exceeds max_files limit ({settings.max_files})."
                    )

                if info.file_size > settings.max_file_bytes:
                    raise ArchiveLimitError(
                        f"File {info.filename!r} exceeds max_file_bytes "
                        f"({settings.max_file_bytes})."
                    )

                target_file = _safe_target(resolved_root, relative_parts)
                target_file.parent.mkdir(parents=True, exist_ok=True)

                entry_bytes, total_bytes = _copy_entry(
                    zf, info, target_file, settings, total_bytes
                )
                _check_ratio(info, entry_bytes, settings)

    except ArchiveError:
        raise
    except (zipfile.BadZipFile, OSError, EOFError) as exc:
        raise InvalidArchiveError(f"Invalid or unreadable ZIP archive: {exc}") from exc

    return ExtractResult(
        root=dest_root,
        extracted_files=extracted_files,
        total_bytes=total_bytes,
        unwrapped_root=unwrap_prefix,
    )


def _validate_entry(info: zipfile.ZipInfo) -> tuple[zipfile.ZipInfo, tuple[str, ...]]:
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise UnsafeArchiveError(f"Symlink entries are not allowed: {info.filename!r}")

    raw_name = info.filename
    if "\x00" in raw_name:
        raise UnsafeArchiveError(f"NUL byte in archive entry name: {raw_name!r}")

    normalized = raw_name.replace("\\", "/")
    if normalized.startswith("/"):
        raise UnsafeArchiveError(f"Absolute paths are not allowed: {raw_name!r}")

    stripped = normalized.rstrip("/")
    if not stripped:
        return info, ()

    parts = PurePosixPath(stripped).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise UnsafeArchiveError(f"Unsafe path traversal in entry: {raw_name!r}")

    if ":" in parts[0]:
        raise UnsafeArchiveError(f"Drive-qualified paths are not allowed: {raw_name!r}")

    return info, parts


def _detect_single_root(
    entries: list[tuple[zipfile.ZipInfo, tuple[str, ...]]],
) -> str | None:
    top_levels: set[str] = set()
    has_files = False

    for info, parts in entries:
        if not parts:
            continue
        top_levels.add(parts[0])
        if len(top_levels) > 1:
            return None
        if not info.is_dir():
            if len(parts) < 2:
                return None
            has_files = True

    if not has_files or len(top_levels) != 1:
        return None
    return next(iter(top_levels))


def _safe_target(resolved_root: Path, relative_parts: tuple[str, ...]) -> Path:
    candidate = resolved_root.joinpath(*relative_parts).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise UnsafeArchiveError(
            f"Entry resolves outside destination directory: {'/'.join(relative_parts)!r}"
        )
    return candidate


def _copy_entry(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    target: Path,
    settings: ArchiveConfig,
    total_bytes: int,
) -> tuple[int, int]:
    entry_bytes = 0
    with zf.open(info, "r") as src, open(target, "wb") as dst:
        while True:
            chunk = src.read(settings.chunk_size)
            if not chunk:
                break
            entry_bytes += len(chunk)
            if entry_bytes > settings.max_file_bytes:
                raise ArchiveLimitError(
                    f"File {info.filename!r} exceeds max_file_bytes "
                    f"({settings.max_file_bytes})."
                )
            total_bytes += len(chunk)
            if total_bytes > settings.max_total_bytes:
                raise ArchiveLimitError(
                    f"Archive exceeds max_total_bytes ({settings.max_total_bytes})."
                )
            _check_ratio(info, entry_bytes, settings)
            dst.write(chunk)
    return entry_bytes, total_bytes


def _check_ratio(
    info: zipfile.ZipInfo, entry_bytes: int, settings: ArchiveConfig
) -> None:
    if entry_bytes <= _RATIO_CHECK_MIN_BYTES or info.compress_size <= 0:
        return
    ratio = entry_bytes / info.compress_size
    if ratio > settings.max_compression_ratio:
        raise ArchiveLimitError(
            f"File {info.filename!r} exceeds max_compression_ratio "
            f"({settings.max_compression_ratio})."
        )
