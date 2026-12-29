"""Walk a repository directory and classify every entry."""

import os
from pathlib import Path

from codebs.ingestion import gitignore, rules
from codebs.ingestion.gitignore import IgnoreScope
from codebs.ingestion.models import (
    EntryKind,
    EntryStatus,
    FileRecord,
    SkipReason,
    WalkConfig,
    WalkResult,
)


def walk_repository(root: Path, config: WalkConfig | None = None) -> WalkResult:
    """Return an inventory of the files under ``root``."""
    settings = config or WalkConfig()
    root_path = Path(root)
    if not root_path.exists():
        raise FileNotFoundError(f"Repository root does not exist: {root_path}")
    if not root_path.is_dir():
        raise NotADirectoryError(f"Repository root is not a directory: {root_path}")

    records: list[FileRecord] = []
    scopes = _with_directory_rules((), str(root_path), "", settings)
    _walk(_list_entries(root_path), root_path, settings, scopes, records)
    records.sort(key=lambda record: record.path)
    return WalkResult(records=tuple(records))


def _list_entries(directory: str | os.PathLike[str]) -> list[os.DirEntry[str]]:
    with os.scandir(directory) as iterator:
        return sorted(iterator, key=lambda entry: entry.name)


def _walk(
    entries: list[os.DirEntry[str]],
    root: Path,
    config: WalkConfig,
    scopes: tuple[IgnoreScope, ...],
    records: list[FileRecord],
) -> None:
    for entry in entries:
        relative = Path(entry.path).relative_to(root).as_posix()
        if entry.is_symlink():
            kind = EntryKind.DIRECTORY if _points_to_directory(entry) else EntryKind.FILE
            records.append(_skipped(relative, kind, SkipReason.SYMLINK))
        elif entry.is_dir(follow_symlinks=False):
            _handle_directory(entry, relative, root, config, scopes, records)
        elif entry.is_file(follow_symlinks=False):
            records.append(_classify_file(entry, relative, config, scopes))
        else:
            records.append(_skipped(relative, EntryKind.FILE, SkipReason.UNREADABLE))


def _handle_directory(
    entry: os.DirEntry[str],
    relative: str,
    root: Path,
    config: WalkConfig,
    scopes: tuple[IgnoreScope, ...],
    records: list[FileRecord],
) -> None:
    is_virtualenv = os.path.isfile(os.path.join(entry.path, rules.VIRTUALENV_MARKER))
    if is_virtualenv or rules.is_excluded_directory_name(
        entry.name, config.extra_excluded_dirs
    ):
        records.append(
            _skipped(relative, EntryKind.DIRECTORY, SkipReason.EXCLUDED_DIRECTORY)
        )
        return
    if gitignore.is_ignored(scopes, relative, is_directory=True):
        records.append(_skipped(relative, EntryKind.DIRECTORY, SkipReason.GITIGNORED))
        return
    try:
        children = _list_entries(entry.path)
    except OSError:
        records.append(_skipped(relative, EntryKind.DIRECTORY, SkipReason.UNREADABLE))
        return
    child_scopes = _with_directory_rules(scopes, entry.path, relative, config)
    _walk(children, root, config, child_scopes, records)

def _classify_file(
    entry: os.DirEntry[str],
    relative: str,
    config: WalkConfig,
    scopes: tuple[IgnoreScope, ...],
) -> FileRecord:
    name = entry.name
    # Checks that need no file access come first, so these files are never opened.
    if rules.is_sensitive_name(name):
        return _skipped(relative, EntryKind.FILE, SkipReason.SENSITIVE)
    if rules.is_lockfile_name(name):
        return _skipped(relative, EntryKind.FILE, SkipReason.LOCKFILE)
    if rules.is_minified_name(name):
        return _skipped(relative, EntryKind.FILE, SkipReason.MINIFIED)
    if rules.is_binary_extension(name):
        return _skipped(relative, EntryKind.FILE, SkipReason.BINARY)
    if gitignore.is_ignored(scopes, relative, is_directory=False):
        return _skipped(relative, EntryKind.FILE, SkipReason.GITIGNORED)
    try:
        size = entry.stat().st_size
    except OSError:
        return _skipped(relative, EntryKind.FILE, SkipReason.UNREADABLE)
    if size > config.max_file_size_bytes:
        return _skipped(relative, EntryKind.FILE, SkipReason.TOO_LARGE, size)
    try:
        with open(entry.path, "rb") as handle:
            head = handle.read(config.binary_sniff_bytes)
    except OSError:
        return _skipped(relative, EntryKind.FILE, SkipReason.UNREADABLE, size)
    if rules.looks_binary(head):
        return _skipped(relative, EntryKind.FILE, SkipReason.BINARY, size)
    return FileRecord(
        path=relative,
        kind=EntryKind.FILE,
        status=EntryStatus.INCLUDED,
        language=rules.detect_language(name),
        size_bytes=size,
    )

def _points_to_directory(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.is_dir()
    except OSError:
        return False


def _skipped(
    relative: str,
    kind: EntryKind,
    reason: SkipReason,
    size_bytes: int | None = None,
) -> FileRecord:
    return FileRecord(
        path=relative,
        kind=kind,
        status=EntryStatus.SKIPPED,
        skip_reason=reason,
        size_bytes=size_bytes,
    )

def _with_directory_rules(
    scopes: tuple[IgnoreScope, ...],
    directory: str,
    base: str,
    config: WalkConfig,
) -> tuple[IgnoreScope, ...]:
    if not config.respect_gitignore:
        return scopes
    scope = gitignore.load_scope(directory, base)
    return scopes if scope is None else (*scopes, scope)