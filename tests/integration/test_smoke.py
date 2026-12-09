"""Smoke tests: the project boots and its public entry points answer."""


def test_openapi_schema_is_served(client):
    response = client.get("/api/schema/")

    assert response.status_code == 200
    assert b"Fuel Route API" in response.content


def test_swagger_ui_is_served(client):
    response = client.get("/api/docs/")

    assert response.status_code == 200


def test_admin_login_page_is_served(client):
    response = client.get("/admin/login/")

    assert response.status_code == 200
