import pytest

from codebs.ingestion.walker import walk_repository
from codebs.rag.chunker import ChunkConfig, chunk_repository, chunk_text


def test_small_file_produces_single_chunk_with_line_range():
    text = "def add(a, b):\n    return a + b\n"

    chunks = chunk_text(text, path="src/math.py", language="python")

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.path == "src/math.py"
    assert chunk.language == "python"
    assert chunk.start_line == 1
    assert chunk.end_line == 2
    assert chunk.chunk_index == 0
    assert chunk.content == text


@pytest.mark.parametrize("empty_text", ["", "   \n\t\n"])
def test_empty_or_whitespace_text_produces_no_chunks(empty_text):
    assert chunk_text(empty_text, path="empty.py", language="python") == ()


def test_splits_large_file_with_overlap_lines():
    lines = [f"line_{i:02d} = {i}\n" for i in range(1, 11)]
    text = "".join(lines)
    # Each line is 12 chars -> max_chars=36 fits 3 lines per chunk, overlap=1
    config = ChunkConfig(max_chars=36, overlap_lines=1)

    chunks = chunk_text(text, path="big.py", language="python", config=config)

    assert [(c.start_line, c.end_line, c.chunk_index) for c in chunks] == [
        (1, 3, 0),
        (3, 5, 1),
        (5, 7, 2),
        (7, 9, 3),
        (9, 10, 4),
    ]
    assert chunks[0].content.splitlines()[-1] == chunks[1].content.splitlines()[0]


def test_oversized_single_line_still_makes_progress():
    long_line = "x" * 200 + "\n"
    text = long_line + "y = 1\n"
    config = ChunkConfig(max_chars=50, overlap_lines=2)

    chunks = chunk_text(text, path="minified_ish.py", language="python", config=config)

    assert len(chunks) == 2
    assert chunks[0].start_line == 1
    assert chunks[0].end_line == 1
    assert chunks[0].content == long_line
    assert chunks[1].start_line == 2
    assert chunks[1].end_line == 2
    assert chunks[1].content == "y = 1\n"


def test_chunk_config_validates_bounds():
    with pytest.raises(ValueError, match="max_chars"):
        ChunkConfig(max_chars=0)
    with pytest.raises(ValueError, match="overlap_lines"):
        ChunkConfig(overlap_lines=-1)


def test_chunk_repository_only_chunks_included_files(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / "empty.py").write_text("   \n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")

    walk_result = walk_repository(tmp_path)
    chunks = chunk_repository(tmp_path, walk_result)

    assert len(chunks) == 1
    assert chunks[0].path == "src/app.py"
    assert chunks[0].language == "python"
    assert chunks[0].content == "print('hi')\n"
