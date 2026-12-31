import io
import stat
import zipfile

import pytest

from codebs.ingestion.archive import (
    ArchiveConfig,
    ArchiveLimitError,
    InvalidArchiveError,
    UnsafeArchiveError,
    _validate_entry,
    extract_zip,
)


def build_zip(entries: dict[str, bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    buf.seek(0)
    return buf


def test_extracts_valid_archive_and_unwraps_single_root(tmp_path):
    archive = build_zip(
        {
            "my-repo-main/README.md": b"# Hello\n",
            "my-repo-main/src/app.py": b"print('hi')\n",
        }
    )
    dest = tmp_path / "out"

    result = extract_zip(archive, dest)

    assert result.extracted_files == 2
    assert result.total_bytes == len(b"# Hello\n") + len(b"print('hi')\n")
    assert result.unwrapped_root == "my-repo-main"
    assert (dest / "README.md").read_bytes() == b"# Hello\n"
    assert (dest / "src" / "app.py").read_bytes() == b"print('hi')\n"
    assert not (dest / "my-repo-main").exists()


def test_does_not_unwrap_when_multiple_top_level_entries_exist(tmp_path):
    archive = build_zip(
        {
            "src/app.py": b"x = 1\n",
            "README.md": b"hi\n",
        }
    )
    dest = tmp_path / "out"

    result = extract_zip(archive, dest)

    assert result.unwrapped_root is None
    assert (dest / "src" / "app.py").exists()
    assert (dest / "README.md").exists()


def test_unwrap_can_be_disabled(tmp_path):
    archive = build_zip({"repo-main/src/app.py": b"x = 1\n"})
    dest = tmp_path / "out"

    result = extract_zip(archive, dest, ArchiveConfig(unwrap_single_root=False))

    assert result.unwrapped_root is None
    assert (dest / "repo-main" / "src" / "app.py").exists()


def test_invalid_zip_raises_invalid_archive_error(tmp_path):
    bad = io.BytesIO(b"not a zip file")

    with pytest.raises(InvalidArchiveError):
        extract_zip(bad, tmp_path / "out")


@pytest.mark.parametrize(
    "bad_name",
    [
        "../escape.txt",
        "sub/../../escape.txt",
        "/etc/passwd",
        "C:\\evil.txt",
        "a\\..\\..\\evil.txt",
    ],
)
def test_unsafe_paths_are_rejected(tmp_path, bad_name):
    archive = build_zip({bad_name: b"boom"})

    with pytest.raises(UnsafeArchiveError):
        extract_zip(archive, tmp_path / "out")


def test_nul_byte_in_entry_name_is_rejected():
    info = zipfile.ZipInfo("placeholder.txt")
    info.filename = "bad\x00name.txt"

    with pytest.raises(UnsafeArchiveError, match="NUL byte"):
        _validate_entry(info)


def test_symlink_entries_are_rejected(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.create_system = 3  # Unix
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, b"/etc/passwd")
    buf.seek(0)

    with pytest.raises(UnsafeArchiveError, match="Symlink"):
        extract_zip(buf, tmp_path / "out")


def test_max_files_limit_is_enforced(tmp_path):
    archive = build_zip({"a.py": b"1", "b.py": b"2", "c.py": b"3"})
    config = ArchiveConfig(max_files=2)

    with pytest.raises(ArchiveLimitError, match="max_files"):
        extract_zip(archive, tmp_path / "out", config)


def test_max_file_bytes_limit_is_enforced(tmp_path):
    archive = build_zip({"big.py": b"x" * 100})
    config = ArchiveConfig(max_file_bytes=50)

    with pytest.raises(ArchiveLimitError, match="max_file_bytes"):
        extract_zip(archive, tmp_path / "out", config)


def test_max_total_bytes_limit_is_enforced(tmp_path):
    archive = build_zip({"a.py": b"x" * 40, "b.py": b"y" * 40})
    config = ArchiveConfig(max_file_bytes=50, max_total_bytes=60)

    with pytest.raises(ArchiveLimitError, match="max_total_bytes"):
        extract_zip(archive, tmp_path / "out", config)


def test_compression_ratio_limit_catches_zip_bomb(tmp_path):
    # 2 MiB of zeros compresses down to a few KiB (ratio >> 10)
    payload = b"\x00" * (2 * 1024 * 1024)
    archive = build_zip({"bomb.txt": payload})
    config = ArchiveConfig(max_compression_ratio=10.0)

    with pytest.raises(ArchiveLimitError, match="max_compression_ratio"):
        extract_zip(archive, tmp_path / "out", config)


@pytest.mark.parametrize(
    "field_name",
    [
        "max_files",
        "max_total_bytes",
        "max_file_bytes",
        "max_compression_ratio",
        "chunk_size",
    ],
)
def test_archive_config_rejects_non_positive_values(field_name):
    with pytest.raises(ValueError, match=field_name):
        ArchiveConfig(**{field_name: 0})


def test_empty_zip_extracts_zero_files(tmp_path):
    archive = build_zip({})
    dest = tmp_path / "out"

    result = extract_zip(archive, dest)

    assert result.extracted_files == 0
    assert result.total_bytes == 0
    assert result.unwrapped_root is None
