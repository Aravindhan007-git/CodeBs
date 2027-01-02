import io
import stat
import zipfile

import httpx

from codebs.api.routes.repos import get_http_client, get_llm_client
from codebs.config import Settings, get_settings


def make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_upload_valid_zip_returns_inventory(client):
    payload = make_zip_bytes(
        {
            "demo-main/.gitignore": b"*.log\n",
            "demo-main/.env": b"SECRET=123\n",
            "demo-main/app.log": b"noise\n",
            "demo-main/src/app.py": b"print('ok')\n",
            "demo-main/README.md": b"# Demo\n",
        }
    )

    response = client.post(
        "/repos/upload",
        files={"file": ("demo-main.zip", payload, "application/zip")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_name"] == "demo-main.zip"
    assert body["repo_id"]
    assert body["unwrapped_root"] == "demo-main"
    assert body["extracted_files"] == 5
    assert body["included_count"] == 3
    assert body["skipped_count"] == 2
    assert body["chunk_count"] == 3
    assert body["languages"] == {"markdown": 1, "python": 1, "unknown": 1}
    assert body["skip_reasons"] == {"gitignored": 1, "sensitive": 1}
    assert [item["path"] for item in body["files"]] == [
        ".gitignore",
        "README.md",
        "src/app.py",
    ]


def test_upload_empty_file_returns_400(client):
    response = client.post(
        "/repos/upload",
        files={"file": ("empty.zip", b"", "application/zip")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Uploaded file is empty."


def test_upload_corrupt_zip_returns_400(client):
    response = client.post(
        "/repos/upload",
        files={"file": ("bad.zip", b"not-a-zip", "application/zip")},
    )

    assert response.status_code == 400


def test_upload_zip_slip_returns_400(client):
    payload = make_zip_bytes({"../evil.txt": b"boom"})

    response = client.post(
        "/repos/upload",
        files={"file": ("evil.zip", payload, "application/zip")},
    )

    assert response.status_code == 400


def test_upload_symlink_zip_returns_400(client):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, b"/etc/passwd")

    response = client.post(
        "/repos/upload",
        files={"file": ("symlink.zip", buf.getvalue(), "application/zip")},
    )

    assert response.status_code == 400


def test_upload_exceeding_max_upload_bytes_returns_413(app, client):
    app.dependency_overrides[get_settings] = lambda: Settings(max_upload_bytes=16)
    payload = make_zip_bytes({"a.py": b"x" * 100})

    response = client.post(
        "/repos/upload",
        files={"file": ("too-big.zip", payload, "application/zip")},
    )

    assert response.status_code == 413


def test_upload_zip_bomb_returns_413(client):
    # 2 MiB of zeros compresses into a tiny ZIP (< 10 KiB) but triggers ratio limit
    payload = make_zip_bytes({"bomb.txt": b"\x00" * (2 * 1024 * 1024)})

    response = client.post(
        "/repos/upload",
        files={"file": ("bomb.zip", payload, "application/zip")},
    )

    assert response.status_code == 413


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_github_import_returns_inventory(app, client):
    payload = make_zip_bytes(
        {
            "owner-demo-abc123/src/main.py": b"print('hello')\n",
            "owner-demo-abc123/.env": b"SECRET=1\n",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://api.github.com/repos/owner/demo/zipball")
        return httpx.Response(200, content=payload)

    app.dependency_overrides[get_http_client] = lambda: _mock_client(handler)

    response = client.post(
        "/repos/github",
        json={"url": "https://github.com/owner/demo"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_name"] == "owner/demo"
    assert body["unwrapped_root"] == "owner-demo-abc123"
    assert body["included_count"] == 1
    assert body["skipped_count"] == 1
    assert body["languages"] == {"python": 1}
    assert body["skip_reasons"] == {"sensitive": 1}


def test_github_import_rejects_non_github_url_with_400(client):
    response = client.post(
        "/repos/github",
        json={"url": "https://example.com/owner/repo"},
    )

    assert response.status_code == 400


def test_github_import_returns_404_when_repo_missing(app, client):
    app.dependency_overrides[get_http_client] = lambda: _mock_client(
        lambda _: httpx.Response(404)
    )

    response = client.post(
        "/repos/github",
        json={"url": "https://github.com/owner/missing"},
    )

    assert response.status_code == 404


def test_github_import_returns_413_when_archive_exceeds_limit(app, client):
    app.dependency_overrides[get_settings] = lambda: Settings(max_upload_bytes=16)
    payload = make_zip_bytes({"owner-demo-abc/a.py": b"x" * 100})
    app.dependency_overrides[get_http_client] = lambda: _mock_client(
        lambda _: httpx.Response(200, content=payload)
    )

    response = client.post(
        "/repos/github",
        json={"url": "https://github.com/owner/demo"},
    )

    assert response.status_code == 413


def test_github_import_returns_502_on_upstream_error(app, client):
    def fail(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    app.dependency_overrides[get_http_client] = lambda: _mock_client(fail)

    response = client.post(
        "/repos/github",
        json={"url": "https://github.com/owner/demo"},
    )

    assert response.status_code == 502


class _FakeLLM:
    def __init__(self, reply: str = "Authentication is in src/auth.py:1-2.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def generate(self, *, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.reply


def _upload_sample_repo(client) -> str:
    payload = make_zip_bytes(
        {
            "repo-main/src/auth.py": b"def verify_token(token):\n    return token == 'ok'\n",
            "repo-main/src/math.py": b"def add(a, b):\n    return a + b\n",
        }
    )
    response = client.post(
        "/repos/upload",
        files={"file": ("repo.zip", payload, "application/zip")},
    )
    assert response.status_code == 200
    return response.json()["repo_id"]


def test_search_repository_returns_ranked_chunks(client):
    repo_id = _upload_sample_repo(client)

    response = client.post(
        f"/repos/{repo_id}/search",
        json={"query": "verify_token", "top_k": 3},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["repo_id"] == repo_id
    assert len(body["results"]) == 1
    assert body["results"][0]["path"] == "src/auth.py"
    assert body["results"][0]["start_line"] == 1


def test_search_unknown_repo_returns_404(client):
    response = client.post(
        "/repos/nonexistent/search",
        json={"query": "auth"},
    )

    assert response.status_code == 404


def test_ask_repository_returns_answer_and_citations(app, client):
    repo_id = _upload_sample_repo(client)
    fake_llm = _FakeLLM()
    app.dependency_overrides[get_llm_client] = lambda: fake_llm

    response = client.post(
        f"/repos/{repo_id}/ask",
        json={"question": "How is verify_token implemented?", "top_k": 3},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["repo_id"] == repo_id
    assert body["answer"] == "Authentication is in src/auth.py:1-2."
    assert len(body["citations"]) == 1
    assert body["citations"][0]["path"] == "src/auth.py"
    assert len(fake_llm.calls) == 1
    assert "verify_token" in fake_llm.calls[0][1]


def test_ask_repository_returns_503_when_llm_not_configured(app, client):
    repo_id = _upload_sample_repo(client)
    app.dependency_overrides[get_settings] = lambda: Settings(llm_api_key=None)

    response = client.post(
        f"/repos/{repo_id}/ask",
        json={"question": "Where is auth?"},
    )

    assert response.status_code == 503


def test_ask_unknown_repo_returns_404(app, client):
    app.dependency_overrides[get_llm_client] = lambda: _FakeLLM()

    response = client.post(
        "/repos/nonexistent/ask",
        json={"question": "Where is auth?"},
    )

    assert response.status_code == 404
