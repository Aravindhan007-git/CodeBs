import os
from pathlib import Path

import pytest

from codebs.ingestion.gitignore import MAX_GITIGNORE_BYTES
from codebs.ingestion.models import (
    EntryKind,
    EntryStatus,
    FileRecord,
    SkipReason,
    WalkConfig,
    WalkResult,
)
from codebs.ingestion.walker import walk_repository


def make_file(root: Path, relative: str, content: str = "x") -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content.encode("utf-8"))


def by_path(result: WalkResult) -> dict[str, FileRecord]:
    return {record.path: record for record in result.records}


def test_normal_file_is_included_with_language_and_size(tmp_path):
    make_file(tmp_path, "src/app.py", "x = 1")

    record = by_path(walk_repository(tmp_path))["src/app.py"]

    assert record.status is EntryStatus.INCLUDED
    assert record.kind is EntryKind.FILE
    assert record.language == "python"
    assert record.size_bytes == 5
    assert record.skip_reason is None


def test_excluded_directory_is_one_record_and_never_entered(tmp_path):
    make_file(tmp_path, "node_modules/pkg/index.js")
    make_file(tmp_path, "src/app.py")

    result = walk_repository(tmp_path)

    assert [record.path for record in result.records] == ["node_modules", "src/app.py"]
    skipped = by_path(result)["node_modules"]
    assert skipped.kind is EntryKind.DIRECTORY
    assert skipped.skip_reason is SkipReason.EXCLUDED_DIRECTORY


def test_virtualenv_is_pruned_by_marker_file_whatever_its_name(tmp_path):
    make_file(tmp_path, "myenv/pyvenv.cfg", "home = x")
    make_file(tmp_path, "myenv/lib/site.py")

    result = walk_repository(tmp_path)

    assert [record.path for record in result.records] == ["myenv"]
    assert result.records[0].skip_reason is SkipReason.EXCLUDED_DIRECTORY


def test_extra_excluded_directories_are_pruned(tmp_path):
    make_file(tmp_path, "vendor/lib.py")
    config = WalkConfig(extra_excluded_dirs=frozenset({"vendor"}))

    records = by_path(walk_repository(tmp_path, config))

    assert records["vendor"].skip_reason is SkipReason.EXCLUDED_DIRECTORY


def test_sensitive_files_are_skipped_but_env_example_is_kept(tmp_path):
    make_file(tmp_path, ".env")
    make_file(tmp_path, ".env.example")
    make_file(tmp_path, "server.pem")

    records = by_path(walk_repository(tmp_path))

    assert records[".env"].skip_reason is SkipReason.SENSITIVE
    assert records["server.pem"].skip_reason is SkipReason.SENSITIVE
    assert records[".env.example"].status is EntryStatus.INCLUDED


def test_lockfiles_are_skipped(tmp_path):
    make_file(tmp_path, "uv.lock")
    make_file(tmp_path, "web/package-lock.json")

    records = by_path(walk_repository(tmp_path))

    assert records["uv.lock"].skip_reason is SkipReason.LOCKFILE
    assert records["web/package-lock.json"].skip_reason is SkipReason.LOCKFILE


def test_minified_files_are_skipped(tmp_path):
    make_file(tmp_path, "static/app.min.js")
    make_file(tmp_path, "static/app.js.map")
    make_file(tmp_path, "static/app.js")

    records = by_path(walk_repository(tmp_path))

    assert records["static/app.min.js"].skip_reason is SkipReason.MINIFIED
    assert records["static/app.js.map"].skip_reason is SkipReason.MINIFIED
    assert records["static/app.js"].status is EntryStatus.INCLUDED


def test_unknown_extension_is_included_as_unknown(tmp_path):
    make_file(tmp_path, "notes.weird")

    record = by_path(walk_repository(tmp_path))["notes.weird"]

    assert record.status is EntryStatus.INCLUDED
    assert record.language == "unknown"


def test_hidden_config_directories_are_kept(tmp_path):
    make_file(tmp_path, ".github/workflows/ci.yml")

    record = by_path(walk_repository(tmp_path))[".github/workflows/ci.yml"]

    assert record.status is EntryStatus.INCLUDED
    assert record.language == "yaml"


def test_paths_use_forward_slashes(tmp_path):
    make_file(tmp_path, "pkg/sub/mod.py")

    assert "pkg/sub/mod.py" in by_path(walk_repository(tmp_path))


def test_results_are_sorted_by_path(tmp_path):
    make_file(tmp_path, "b.py")
    make_file(tmp_path, "c/d.py")
    make_file(tmp_path, "a.py")

    paths = [record.path for record in walk_repository(tmp_path).records]

    assert paths == ["a.py", "b.py", "c/d.py"]


def test_missing_root_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        walk_repository(tmp_path / "does-not-exist")


def test_file_as_root_raises(tmp_path):
    make_file(tmp_path, "file.txt")

    with pytest.raises(NotADirectoryError):
        walk_repository(tmp_path / "file.txt")


def test_symlinks_are_skipped_and_never_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_file(outside, "secret.txt")
    repo = tmp_path / "repo"
    repo.mkdir()
    make_file(repo, "real.py")
    try:
        (repo / "link_file.txt").symlink_to(outside / "secret.txt")
        (repo / "link_dir").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available in this environment.")

    records = by_path(walk_repository(repo))

    assert records["link_file.txt"].skip_reason is SkipReason.SYMLINK
    assert records["link_dir"].skip_reason is SkipReason.SYMLINK
    assert records["link_dir"].kind is EntryKind.DIRECTORY
    assert "link_dir/secret.txt" not in records
    assert records["real.py"].status is EntryStatus.INCLUDED


def test_unreadable_directory_is_recorded_and_the_walk_continues(tmp_path, monkeypatch):
    make_file(tmp_path, "locked/x.py")
    make_file(tmp_path, "ok.py")
    real_scandir = os.scandir

    def fake_scandir(path):
        if Path(path).name == "locked":
            raise PermissionError("denied")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", fake_scandir)

    records = by_path(walk_repository(tmp_path))

    assert records["locked"].skip_reason is SkipReason.UNREADABLE
    assert records["locked"].kind is EntryKind.DIRECTORY
    assert "locked/x.py" not in records
    assert records["ok.py"].status is EntryStatus.INCLUDED
    

def test_sensitive_takes_precedence_over_minified(tmp_path):
    make_file(tmp_path, "id_rsa.min.js")

    record = by_path(walk_repository(tmp_path))["id_rsa.min.js"]

    assert record.skip_reason is SkipReason.SENSITIVE
    
    
def test_pipfile_is_included_but_its_lockfile_is_skipped(tmp_path):
    make_file(tmp_path, "Pipfile")
    make_file(tmp_path, "Pipfile.lock")

    records = by_path(walk_repository(tmp_path))

    assert records["Pipfile"].status is EntryStatus.INCLUDED
    assert records["Pipfile"].language == "toml"
    assert records["Pipfile.lock"].skip_reason is SkipReason.LOCKFILE
    
    
def test_empty_directory_returns_no_records(tmp_path):
    result = walk_repository(tmp_path)

    assert result.records == ()
    assert result.included_count == 0
    assert result.skipped_count == 0
    
def make_bytes(root: Path, relative: str, content: bytes) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def file_name(target: object) -> str:
    return Path(target).name if isinstance(target, (str, os.PathLike)) else ""

def test_file_over_the_limit_is_skipped_with_its_size(tmp_path):
    make_bytes(tmp_path, "big.py", b"x" * 11)
    config = WalkConfig(max_file_size_bytes=10)

    record = by_path(walk_repository(tmp_path, config))["big.py"]

    assert record.skip_reason is SkipReason.TOO_LARGE
    assert record.size_bytes == 11
    assert record.language is None


def test_file_exactly_at_the_limit_is_included(tmp_path):
    make_bytes(tmp_path, "edge.py", b"x" * 10)
    config = WalkConfig(max_file_size_bytes=10)

    record = by_path(walk_repository(tmp_path, config))["edge.py"]

    assert record.status is EntryStatus.INCLUDED


def test_binary_extension_is_skipped_by_name(tmp_path):
    make_bytes(tmp_path, "logo.png", b"not really an image")

    record = by_path(walk_repository(tmp_path))["logo.png"]

    assert record.skip_reason is SkipReason.BINARY


def test_file_with_a_nul_byte_is_skipped_as_binary(tmp_path):
    make_bytes(tmp_path, "data.weird", b"ab\x00cd")

    record = by_path(walk_repository(tmp_path))["data.weird"]

    assert record.skip_reason is SkipReason.BINARY
    assert record.size_bytes == 5


def test_nul_byte_beyond_the_sniff_window_is_not_detected(tmp_path):
    make_bytes(tmp_path, "late.weird", b"abcd\x00")
    config = WalkConfig(binary_sniff_bytes=4)

    record = by_path(walk_repository(tmp_path, config))["late.weird"]

    assert record.status is EntryStatus.INCLUDED


def test_sensitive_files_are_never_opened(tmp_path, monkeypatch):
    make_file(tmp_path, ".env", "SECRET=1")
    make_file(tmp_path, "app.py", "x = 1")
    opened: list[str] = []
    real_open = open

    def spy_open(target, *args, **kwargs):
        opened.append(file_name(target))
        return real_open(target, *args, **kwargs)

    monkeypatch.setattr("builtins.open", spy_open)

    walk_repository(tmp_path)

    assert "app.py" in opened
    assert ".env" not in opened


def test_unreadable_file_is_recorded_and_the_walk_continues(tmp_path, monkeypatch):
    make_file(tmp_path, "locked.py")
    make_file(tmp_path, "ok.py")
    real_open = open

    def fake_open(target, *args, **kwargs):
        if file_name(target) == "locked.py":
            raise PermissionError("denied")
        return real_open(target, *args, **kwargs)

    monkeypatch.setattr("builtins.open", fake_open)

    records = by_path(walk_repository(tmp_path))

    assert records["locked.py"].skip_reason is SkipReason.UNREADABLE
    assert records["locked.py"].size_bytes == 1
    assert records["ok.py"].status is EntryStatus.INCLUDED

def test_gitignored_file_is_skipped(tmp_path):
    make_file(tmp_path, ".gitignore", "*.log\n")
    make_file(tmp_path, "app.log")
    make_file(tmp_path, "app.py")

    records = by_path(walk_repository(tmp_path))

    assert records["app.log"].skip_reason is SkipReason.GITIGNORED
    assert records["app.py"].status is EntryStatus.INCLUDED
    assert records[".gitignore"].status is EntryStatus.INCLUDED


def test_gitignored_directory_is_pruned(tmp_path):
    make_file(tmp_path, ".gitignore", "generated/\n")
    make_file(tmp_path, "generated/a.py")
    make_file(tmp_path, "src/b.py")

    records = by_path(walk_repository(tmp_path))

    assert records["generated"].skip_reason is SkipReason.GITIGNORED
    assert records["generated"].kind is EntryKind.DIRECTORY
    assert "generated/a.py" not in records
    assert records["src/b.py"].status is EntryStatus.INCLUDED


def test_nested_gitignore_applies_only_below_its_folder(tmp_path):
    make_file(tmp_path, "pkg/.gitignore", "*.tmp\n")
    make_file(tmp_path, "pkg/a.tmp")
    make_file(tmp_path, "pkg/deep/b.tmp")
    make_file(tmp_path, "other/c.tmp")

    records = by_path(walk_repository(tmp_path))

    assert records["pkg/a.tmp"].skip_reason is SkipReason.GITIGNORED
    assert records["pkg/deep/b.tmp"].skip_reason is SkipReason.GITIGNORED
    assert records["other/c.tmp"].status is EntryStatus.INCLUDED


def test_gitignore_is_not_applied_when_switched_off(tmp_path):
    make_file(tmp_path, ".gitignore", "*.log\n")
    make_file(tmp_path, "app.log")
    config = WalkConfig(respect_gitignore=False)

    record = by_path(walk_repository(tmp_path, config))["app.log"]

    assert record.status is EntryStatus.INCLUDED


def test_gitignore_negation_cannot_bring_back_skipped_files(tmp_path):
    make_file(tmp_path, ".gitignore", "!.env\n!uv.lock\n!logo.png\n")
    make_file(tmp_path, ".env", "SECRET=1")
    make_file(tmp_path, "uv.lock")
    make_bytes(tmp_path, "logo.png", b"x")

    records = by_path(walk_repository(tmp_path))

    assert records[".env"].skip_reason is SkipReason.SENSITIVE
    assert records["uv.lock"].skip_reason is SkipReason.LOCKFILE
    assert records["logo.png"].skip_reason is SkipReason.BINARY


def test_oversized_gitignore_is_not_applied(tmp_path):
    padding = "#" * MAX_GITIGNORE_BYTES
    make_file(tmp_path, ".gitignore", "*.py\n" + padding)
    make_file(tmp_path, "app.py")

    record = by_path(walk_repository(tmp_path))["app.py"]

    assert record.status is EntryStatus.INCLUDED


def test_unreadable_gitignore_is_ignored_and_the_walk_continues(tmp_path, monkeypatch):
    make_file(tmp_path, ".gitignore", "*.py\n")
    make_file(tmp_path, "app.py")
    real_open = open

    def fake_open(target, *args, **kwargs):
        if file_name(target) == ".gitignore":
            raise PermissionError("denied")
        return real_open(target, *args, **kwargs)

    monkeypatch.setattr("builtins.open", fake_open)

    records = by_path(walk_repository(tmp_path))

    assert records["app.py"].status is EntryStatus.INCLUDED
    assert records[".gitignore"].skip_reason is SkipReason.UNREADABLE