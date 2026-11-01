import pytest

from bank import Account, InsufficientFunds


def test_deposit_and_withdraw():
    account = Account("ana", 100)
    account.deposit(50)
    account.withdraw(30)
    assert account.balance == 120
    assert account.history == [("deposit", 50), ("withdraw", 30)]


def test_overdraw():
    with pytest.raises(InsufficientFunds):
        Account("ana", 10).withdraw(20)
