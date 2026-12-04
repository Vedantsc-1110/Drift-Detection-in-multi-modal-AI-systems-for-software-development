from decimal import Decimal
from inventory import PRICES


def total(item, quantity):
    if quantity < 1:
        raise ValueError("quantity must be positive")
    return PRICES[item] * Decimal(quantity)


if __name__ == "__main__":
    print(f"Two notebooks cost ${total('notebook', 2):.2f}")
