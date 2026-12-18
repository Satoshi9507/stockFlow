"""In-memory product storage.

Data is lost every time the server restarts and is not shared between
several processes: run a single Uvicorn process.
"""

from threading import Lock

from app.models import Product

class InsufficientStockError(Exception):
    """Raised when a withdrawal asks for more than the available stock."""

    def __init__(self, available: int, requested: int) -> None:
        self.available = available
        self.requested = requested
        super().__init__(
            f"Insufficient stock: {available} available, {requested} requested"
        )


class ProductStore:
    def __init__(self) -> None:
        self._products: dict[int, Product] = {}
        self._next_id = 1
        # FastAPI may handle several requests in parallel (threads):
        # the lock prevents two creations from getting the same id.
        self._lock = Lock()

    def list_all(self) -> list[Product]:
        with self._lock:
            return list(self._products.values())

    def get(self, product_id: int) -> Product | None:
        with self._lock:
            return self._products.get(product_id)

    def create(self, name: str, quantity: int) -> Product:
        with self._lock:
            product = Product(id=self._next_id, name=name, quantity=quantity)
            self._products[product.id] = product
            # The counter only goes up, so a deleted id is never reused.
            self._next_id += 1
            return product
        
    def withdraw(self, product_id: int, quantity: int) -> Product | None:
        """Remove `quantity` from the stock of a product.

        Return the updated product, or None if it does not exist.
        Raise InsufficientStockError (stock unchanged) if quantity > stock.
        Check and update happen under the same lock.
        """
        with self._lock:
            product = self._products.get(product_id)
            if product is None:
                return None
            if quantity > product.quantity:
                raise InsufficientStockError(product.quantity, quantity)
            updated = product.model_copy(
                update={"quantity": product.quantity - quantity}
            )
            self._products[product_id] = updated
            return updated

    def delete(self, product_id: int) -> bool:
        """Return True if the product existed and was deleted."""
        with self._lock:
            return self._products.pop(product_id, None) is not None

    def reset(self) -> None:
        """Empty the storage and reset the id counter to 1 (used by the tests)."""
        with self._lock:
            self._products.clear()
            self._next_id = 1


store = ProductStore()
