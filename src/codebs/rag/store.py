"""Bounded in-memory store for indexed repositories (Phase 1)."""

import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass

from codebs.ingestion.service import RepoInspection
from codebs.rag.retriever import BM25Retriever


@dataclass(frozen=True)
class IndexedRepo:
    """An uploaded or imported repository ready for retrieval and Q&A."""

    repo_id: str
    source_name: str
    inspection: RepoInspection
    retriever: BM25Retriever


class RepoStore:
    """Thread-safe LRU-bounded repository store."""

    def __init__(self, max_repos: int = 20) -> None:
        if max_repos <= 0:
            raise ValueError(f"max_repos must be positive, got {max_repos}.")
        self._max_repos = max_repos
        self._items: OrderedDict[str, IndexedRepo] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, source_name: str, inspection: RepoInspection) -> IndexedRepo:
        """Index ``inspection`` and store it under a new ``repo_id``."""
        repo_id = uuid.uuid4().hex
        retriever = BM25Retriever(inspection.chunks)
        record = IndexedRepo(
            repo_id=repo_id,
            source_name=source_name,
            inspection=inspection,
            retriever=retriever,
        )
        with self._lock:
            self._items[repo_id] = record
            self._items.move_to_end(repo_id)
            while len(self._items) > self._max_repos:
                self._items.popitem(last=False)
        return record

    def get(self, repo_id: str) -> IndexedRepo | None:
        """Return an indexed repository by ID, refreshing its LRU position."""
        with self._lock:
            record = self._items.get(repo_id)
            if record is not None:
                self._items.move_to_end(repo_id)
            return record

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
