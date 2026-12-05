from pathlib import Path

from app.main import app


REQUIRED_ROUTES = {
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/auth/me"),
    ("GET", "/api/categories"),
    ("POST", "/api/categories"),
    ("PUT", "/api/categories/{item_id}"),
    ("DELETE", "/api/categories/{item_id}"),
    ("GET", "/api/products"),
    ("POST", "/api/products"),
    ("PUT", "/api/products/{item_id}"),
    ("DELETE", "/api/products/{item_id}"),
    ("GET", "/api/inventory"),
    ("POST", "/api/inventory"),
    ("PUT", "/api/inventory/{item_id}"),
    ("DELETE", "/api/inventory/{item_id}"),
    ("POST", "/api/inventory/consume/{product_id}"),
    ("GET", "/api/users"),
    ("PUT", "/api/users/{item_id}"),
    ("DELETE", "/api/users/{item_id}"),
}


def test_required_cruds_and_auth_routes_are_registered():
    routes = {(method, getattr(route, "path", "")) for route in app.routes for method in getattr(route, "methods", set())}
    assert REQUIRED_ROUTES <= routes


def test_schema_contains_five_required_data_areas():
    schema = Path(__file__).parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    normalized = schema.replace("`", "")
    for table in ("users", "refresh_tokens", "categories", "products", "inventory_batches"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in normalized
    assert "remaining_quantity" in normalized
    assert "FOREIGN KEY" in normalized
