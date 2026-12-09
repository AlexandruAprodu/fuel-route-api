"""Smoke tests: the project boots and its public entry points answer."""


def test_openapi_schema_is_served(client):
    """The OpenAPI schema is served and names the API."""
    response = client.get("/api/schema/")

    assert response.status_code == 200
    assert b"Fuel Route API" in response.content


def test_swagger_ui_is_served(client):
    """The Swagger UI page is served."""
    response = client.get("/api/docs/")

    assert response.status_code == 200


def test_admin_login_page_is_served(client):
    """The admin login page is served, with its static assets set up."""
    response = client.get("/admin/login/")

    assert response.status_code == 200
