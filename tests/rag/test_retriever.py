import pytest

from codebs.rag.chunker import CodeChunk
from codebs.rag.retriever import BM25Retriever, tokenize_code


def make_chunk(path: str, content: str, start_line: int = 1) -> CodeChunk:
    end_line = start_line + max(1, len(content.splitlines())) - 1
    return CodeChunk(
        path=path,
        language="python",
        start_line=start_line,
        end_line=end_line,
        chunk_index=0,
        content=content,
    )


def test_tokenize_code_splits_snake_case_camel_case_and_paths():
    tokens = tokenize_code("src/auth/jwtHandler.py: verify_access_token")

    assert tokens == [
        "src",
        "auth",
        "jwt",
        "handler",
        "py",
        "verify",
        "access",
        "token",
    ]


def test_retriever_ranks_relevant_chunk_first():
    auth_chunk = make_chunk(
        "src/auth/login.py",
        "def authenticate_user(username, password):\n    return verify_hash(password)\n",
    )
    health_chunk = make_chunk(
        "src/api/health.py",
        "def health_check():\n    return {'status': 'ok'}\n",
    )
    retriever = BM25Retriever([health_chunk, auth_chunk])

    results = retriever.retrieve("How do we authenticate a user password?", top_k=2)

    assert len(results) == 1
    assert results[0].chunk == auth_chunk
    assert results[0].score > 0.0


def test_retriever_matches_path_tokens():
    chunk = make_chunk("src/database/migrations.py", "def run():\n    pass\n")
    retriever = BM25Retriever([chunk])

    results = retriever.retrieve("database migrations", top_k=3)

    assert len(results) == 1
    assert results[0].chunk == chunk


def test_retriever_returns_empty_for_empty_corpus_or_no_matches():
    empty_retriever = BM25Retriever([])
    assert empty_retriever.retrieve("anything") == ()

    retriever = BM25Retriever([make_chunk("a.py", "x = 1\n")])
    assert retriever.retrieve("nonexistent_symbol") == ()
    assert retriever.retrieve("   ") == ()


def test_retriever_validates_parameters():
    with pytest.raises(ValueError, match="k1"):
        BM25Retriever([], k1=0)
    with pytest.raises(ValueError, match="b"):
        BM25Retriever([], b=1.5)

    retriever = BM25Retriever([])
    with pytest.raises(ValueError, match="top_k"):
        retriever.retrieve("test", top_k=0)
