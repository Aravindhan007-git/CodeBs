"""Build grounded RAG prompts from retrieved code chunks."""

from collections.abc import Sequence
from dataclasses import dataclass

from codebs.rag.retriever import RetrievedChunk

DEFAULT_MAX_CONTEXT_CHARS = 12_000

SYSTEM_PROMPT = (
    "You are CodeBs, an AI assistant that answers questions about a software "
    "repository using only the provided source code snippets.\n"
    "Rules:\n"
    "1. Ground every claim in the provided snippets and cite file paths with line "
    "ranges (for example, `src/app.py:10-25`).\n"
    "2. Do not invent files, symbols, or behavior that are not present in the "
    "snippets.\n"
    "3. If the provided snippets do not contain enough information to answer, "
    "explicitly say what is missing."
)


@dataclass(frozen=True)
class RagPrompt:
    """System and user messages ready for an LLM chat completion call."""

    system: str
    user: str
    included_chunks: tuple[RetrievedChunk, ...]


def _format_chunk(index: int, item: RetrievedChunk) -> str:
    chunk = item.chunk
    header = f"### [{index}] {chunk.path}:{chunk.start_line}-{chunk.end_line} ({chunk.language})"
    body = chunk.content.rstrip("\n")
    return f"{header}\n```{chunk.language}\n{body}\n```"


def build_rag_prompt(
    question: str,
    retrieved: Sequence[RetrievedChunk],
    *,
    max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
) -> RagPrompt:
    """Assemble a grounded prompt fitting retrieved chunks within ``max_context_chars``."""
    cleaned_question = question.strip()
    if not cleaned_question:
        raise ValueError("Question must not be empty.")
    if max_context_chars <= 0:
        raise ValueError(
            f"max_context_chars must be positive, got {max_context_chars}."
        )

    blocks: list[str] = []
    included: list[RetrievedChunk] = []
    used_chars = 0

    for item in retrieved:
        block = _format_chunk(len(blocks) + 1, item)
        separator_len = 2 if blocks else 0
        if blocks and used_chars + separator_len + len(block) > max_context_chars:
            break
        if not blocks and len(block) > max_context_chars:
            block = block[:max_context_chars]
        blocks.append(block)
        included.append(item)
        used_chars += separator_len + len(block)

    context_section = (
        "\n\n".join(blocks)
        if blocks
        else "No matching code snippets were retrieved from the repository."
    )
    user_prompt = (
        f"Repository code snippets:\n\n{context_section}\n\n"
        f"Question:\n{cleaned_question}"
    )

    return RagPrompt(
        system=SYSTEM_PROMPT,
        user=user_prompt,
        included_chunks=tuple(included),
    )
