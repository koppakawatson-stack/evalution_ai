def add(a: int, b: int) -> int:
    """Adds two integers securely."""
    return a + b


def calculate_discount(price: float, discount_percent: float) -> float:
    """Calculates discounted price cleanly."""
    if not (0 <= discount_percent <= 100):
        raise ValueError("Invalid discount percentage")
    return price * (1.0 - (discount_percent / 100.0))

