import pytest

from codebs.rag.chunker import CodeChunk
from codebs.rag.prompt import build_rag_prompt
from codebs.rag.retriever import RetrievedChunk


def make_retrieved(path: str, content: str, score: float = 1.0) -> RetrievedChunk:
    chunk = CodeChunk(
        path=path,
        language="python",
        start_line=10,
        end_line=12,
        chunk_index=0,
        content=content,
    )
    return RetrievedChunk(chunk=chunk, score=score)


def test_build_rag_prompt_includes_citations_and_question():
    item = make_retrieved("src/app.py", "def create_app():\n    return FastAPI()\n")

    prompt = build_rag_prompt("Where is the app created?", [item])

    assert "only the provided source code" in prompt.system
    assert "### [1] src/app.py:10-12 (python)" in prompt.user
    assert "def create_app():" in prompt.user
    assert "Where is the app created?" in prompt.user
    assert prompt.included_chunks == (item,)


def test_build_rag_prompt_respects_max_context_chars():
    first = make_retrieved("a.py", "x = 1\n" * 5)
    second = make_retrieved("b.py", "y = 2\n" * 20)

    prompt = build_rag_prompt("Explain", [first, second], max_context_chars=100)

    assert prompt.included_chunks == (first,)
    assert "a.py:10-12" in prompt.user
    assert "b.py:10-12" not in prompt.user


def test_build_rag_prompt_handles_empty_retrieval():
    prompt = build_rag_prompt("Where is auth?", [])

    assert "No matching code snippets were retrieved" in prompt.user
    assert prompt.included_chunks == ()


def test_build_rag_prompt_validates_inputs():
    with pytest.raises(ValueError, match="Question"):
        build_rag_prompt("   ", [])
    with pytest.raises(ValueError, match="max_context_chars"):
        build_rag_prompt("Valid?", [], max_context_chars=0)
