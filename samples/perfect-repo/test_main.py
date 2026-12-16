import pytest
from main import add, calculate_discount


def test_add():
    assert add(2, 3) == 5
    assert add(-1, 1) == 0


def test_calculate_discount():
    assert calculate_discount(100.0, 20.0) == 80.0
    with pytest.raises(ValueError):
        calculate_discount(100.0, 150.0)

