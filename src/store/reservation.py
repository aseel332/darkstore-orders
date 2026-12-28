"""Reserve stock and save the order in one all-or-nothing step.

THIS FILE IS ASEEL'S EXERCISE. Read docs/exercise-reserve-stock.md first, then run:

    .venv/bin/pytest tests/test_reserve_stock.py
"""

from store.errors import DuplicateOrder, OutOfStock, StockBusy  # noqa: F401


def reserve_stock(client, products_table, orders_table, order):
    """Take stock for every item in the order and save the order, or do nothing at all.

    client          DynamoDB client that accepts plain Python values
    products_table  table name; each product has "id" (the key) and "stock"
    orders_table    table name; each order has "orderId" (the key)
    order           {"orderId": "ord-1", "status": "PLACED",
                     "items": [{"productId": "assam-tea", "quantity": 2, ...}], ...}

    Returns None when it works. Otherwise raises:
      DuplicateOrder            an order with this orderId is already saved
      OutOfStock(product_ids)   those products do not have enough stock
      StockBusy                 another order touched the same stock at the same moment
    """
    raise NotImplementedError("Aseel writes this function")
