import importlib

import pytest
from fastapi.testclient import TestClient

from app import main
from app.store import store


@pytest.fixture(autouse=True)
def empty_store():
    """Every test starts with an empty storage and an id counter set to 1."""
    store.reset()


@pytest.fixture
def client(monkeypatch):
    """API client using the default configuration.

    The variables are removed so that the tests do not depend on the machine.
    The module is reloaded because it reads them when it is imported.
    """
    monkeypatch.delenv("APP_NAME", raising=False)
    monkeypatch.delenv("APP_VERSION", raising=False)
    importlib.reload(main)
    return TestClient(main.app)


def create_product(client, name="MacBook Pro", quantity=10):
    response = client.post("/products", json={"name": name, "quantity": quantity})
    assert response.status_code == 201
    return response.json()


# --- System ------------------------------------------------------------------


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_default_version(client):
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"name": "StockFlow", "version": "1.0.0"}


def test_version_uses_environment_variables(monkeypatch):
    monkeypatch.setenv("APP_NAME", "My Shop")
    monkeypatch.setenv("APP_VERSION", "9.9.9")
    importlib.reload(main)
    client = TestClient(main.app)

    assert client.get("/version").json() == {"name": "My Shop", "version": "9.9.9"}

    # The same values are shown in the Swagger documentation.
    info = client.get("/openapi.json").json()["info"]
    assert (info["title"], info["version"]) == ("My Shop", "9.9.9")


# --- Read --------------------------------------------------------------------


def test_list_is_empty_at_start(client):
    response = client.get("/products")
    assert response.status_code == 200
    assert response.json() == []


def test_get_existing_product(client):
    created = create_product(client)

    response = client.get(f"/products/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_get_unknown_product_returns_404(client):
    response = client.get("/products/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Product 999 not found"}


# --- Create ------------------------------------------------------------------


def test_create_product(client):
    response = client.post("/products", json={"name": "MacBook Pro", "quantity": 10})
    assert response.status_code == 201
    assert response.json() == {"id": 1, "name": "MacBook Pro", "quantity": 10}

    assert client.get("/products").json() == [response.json()]


def test_create_accepts_zero_quantity(client):
    created = create_product(client, quantity=0)
    assert created["quantity"] == 0


@pytest.mark.parametrize("quantity", [-1, 1.5, "10", None])
def test_create_rejects_invalid_quantity(client, quantity):
    response = client.post("/products", json={"name": "Mouse", "quantity": quantity})
    assert response.status_code == 422
    assert client.get("/products").json() == []


@pytest.mark.parametrize("name", ["", "   ", "a" * 101])
def test_create_rejects_invalid_name(client, name):
    response = client.post("/products", json={"name": name, "quantity": 10})
    assert response.status_code == 422
    assert client.get("/products").json() == []


def test_create_strips_spaces_before_checking_name_length(client):
    created = create_product(client, name="  " + "a" * 100 + "  ")
    assert created["name"] == "a" * 100


# --- Delete ------------------------------------------------------------------


def test_delete_product(client):
    created = create_product(client)

    response = client.delete(f"/products/{created['id']}")
    assert response.status_code == 204
    assert response.content == b""

    assert client.get(f"/products/{created['id']}").status_code == 404


def test_delete_unknown_product_returns_404(client):
    response = client.delete("/products/999")
    assert response.status_code == 404


# --- Ids ---------------------------------------------------------------------


def test_ids_are_incremented(client):
    first = create_product(client, "Keyboard")
    second = create_product(client, "Mouse")
    assert (first["id"], second["id"]) == (1, 2)


def test_deleted_id_is_not_reused(client):
    first = create_product(client, "Keyboard")
    client.delete(f"/products/{first['id']}")

    second = create_product(client, "Mouse")
    assert second["id"] == 2

# --- Withdraw ----------------------------------------------------------------


def test_withdraw(client):
    created = client.post("/products", json={"name": "PC", "quantity": 10})
    assert created.status_code == 201
    url = f"/products/{created.json()['id']}"

    response = client.post(url + "/withdraw", json={"quantity": 3})
    assert response.status_code == 200
    assert response.json()["quantity"] == 7
    assert client.get(url).json()["quantity"] == 7


def test_withdraw_full_stock_returns_zero_quantity(client):
    created = create_product(client, name="Keyboard", quantity=5)
    url = f"/products/{created['id']}"

    response = client.post(url + "/withdraw", json={"quantity": 5})
    assert response.status_code == 200
    assert response.json()["quantity"] == 0
    assert client.get(url).json()["quantity"] == 0


def test_insufficient_stock(client):
    created = client.post("/products", json={"name": "PC", "quantity": 2})
    assert created.status_code == 201
    url = f"/products/{created.json()['id']}"

    response = client.post(url + "/withdraw", json={"quantity": 3})
    assert response.status_code == 409
    assert client.get(url).json()["quantity"] == 2


def test_withdraw_unknown_product_returns_404(client):
    response = client.post("/products/999/withdraw", json={"quantity": 3})
    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"quantity": None},
        {"quantity": 0},
        {"quantity": -1},
        {"quantity": -10},
        {"quantity": 1.5},
        {"quantity": "3"},
        {"quantity": True},
        {"quantity": False},
        {"quantity": [3]},
        {"quantity": {"value": 3}},
    ],
)
def test_withdraw_rejects_invalid_quantity_and_keeps_stock(client, payload):
    created = create_product(client, name="Monitor", quantity=10)
    url = f"/products/{created['id']}"

    response = client.post(url + "/withdraw", json=payload)
    assert response.status_code == 422
    assert client.get(url).json()["quantity"] == 10


def test_withdraw_does_not_affect_other_products_or_id_sequence(client):
    first = create_product(client, name="Laptop", quantity=10)
    second = create_product(client, name="Dock", quantity=6)

    response = client.post(f"/products/{first['id']}/withdraw", json={"quantity": 10})
    assert response.status_code == 200

    assert client.get(f"/products/{second['id']}").json() == second
    assert client.get(f"/products/{first['id']}").json()["quantity"] == 0

    third = create_product(client, name="Cable", quantity=2)
    assert third["id"] == 3