from pathlib import Path

import pytest

from codebs.ingestion.archive import ExtractResult
from codebs.ingestion.models import WalkResult
from codebs.ingestion.service import RepoInspection
from codebs.rag.chunker import CodeChunk
from codebs.rag.store import RepoStore


def make_inspection(path: str = "app.py", content: str = "x = 1\n") -> RepoInspection:
    return RepoInspection(
        extract=ExtractResult(root=Path("."), extracted_files=1, total_bytes=len(content)),
        walk=WalkResult(records=()),
        included_files=(),
        languages={"python": 1},
        skip_reasons={},
        chunks=(
            CodeChunk(
                path=path,
                language="python",
                start_line=1,
                end_line=1,
                chunk_index=0,
                content=content,
            ),
        ),
    )


def test_repo_store_adds_and_retrieves_by_id():
    store = RepoStore(max_repos=5)
    record = store.add("demo", make_inspection())

    assert len(store) == 1
    assert store.get(record.repo_id) == record
    assert store.get("missing") is None


def test_repo_store_evicts_least_recently_used():
    store = RepoStore(max_repos=2)
    first = store.add("one", make_inspection("one.py"))
    second = store.add("two", make_inspection("two.py"))

    # Touch `first` so `second` becomes the LRU entry
    assert store.get(first.repo_id) is not None

    third = store.add("three", make_inspection("three.py"))

    assert len(store) == 2
    assert store.get(first.repo_id) is not None
    assert store.get(second.repo_id) is None
    assert store.get(third.repo_id) is not None


def test_repo_store_rejects_non_positive_max_repos():
    with pytest.raises(ValueError, match="max_repos"):
        RepoStore(max_repos=0)
