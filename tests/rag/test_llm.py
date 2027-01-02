import httpx
import pytest

from codebs.rag.llm import LLMUpstreamError, OpenAICompatibleClient


def test_openai_compatible_client_returns_message_content():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://example.test/v1/chat/completions")
        assert request.headers["Authorization"] == "Bearer secret-key"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "  Grounded answer.  "}}]},
        )

    client = OpenAICompatibleClient(
        api_key="secret-key",
        model="gpt-4o-mini",
        base_url="https://example.test/v1/",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = client.generate(system="sys", user="usr")

    assert result == "Grounded answer."


def test_openai_compatible_client_raises_on_http_error():
    client = OpenAICompatibleClient(
        api_key="secret-key",
        model="gpt-4o-mini",
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(429))
        ),
    )

    with pytest.raises(LLMUpstreamError, match="429"):
        client.generate(system="sys", user="usr")


def test_openai_compatible_client_raises_on_malformed_json():
    client = OpenAICompatibleClient(
        api_key="secret-key",
        model="gpt-4o-mini",
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))
        ),
    )

    with pytest.raises(LLMUpstreamError, match="Unexpected response format"):
        client.generate(system="sys", user="usr")
