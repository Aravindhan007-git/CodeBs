import io
import stat
import zipfile

import httpx

from codebs.api.routes.repos import get_http_client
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
    assert body["unwrapped_root"] == "demo-main"
    assert body["extracted_files"] == 5
    assert body["included_count"] == 3
    assert body["skipped_count"] == 2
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
