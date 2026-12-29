"""Things that can go wrong, named so each caller can decide what to do."""


class InvalidOrder(Exception):
    """The request itself is wrong, such as an unknown product."""


class OutOfStock(Exception):
    """At least one product does not have enough stock. Nothing was reserved."""

    def __init__(self, product_ids):
        super().__init__(f"Not enough stock: {', '.join(product_ids)}")
        self.product_ids = product_ids


class DuplicateOrder(Exception):
    """This order was already saved. Nothing was reserved a second time."""


class StockBusy(Exception):
    """Another order changed the same stock at the same moment. Safe to try again."""


class AlreadyAssigned(Exception):
    """This order already has a robot."""


class RecordBusy(Exception):
    """Something else changed the same order or robot at that moment. Safe to try again."""


class NoRobotFree(Exception):
    """The order waited too long and every robot is still busy."""
