import pytest
from main import greet, process_payment


def test_greet():
    assert greet("Alice") == "Hello, Alice!"


def test_process_payment():
    with pytest.raises(NotImplementedError):
        process_payment(50.0)

