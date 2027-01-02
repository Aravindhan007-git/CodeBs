def test_landing_page_is_served_as_html(client):
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "CodeBs" in response.text
    assert "/static/styles.css" in response.text
    assert "/static/app.js" in response.text


def test_landing_page_is_not_listed_in_the_api_schema(client):
    schema = client.get("/openapi.json").json()

    assert "/" not in schema["paths"]


def test_static_ui_assets_are_served(client):
    css = client.get("/static/styles.css")
    js = client.get("/static/app.js")

    assert css.status_code == 200
    assert "color-scheme" in css.text
    assert js.status_code == 200
    assert "/repos/upload" in js.text
