import pytest

from bank import Account, InsufficientFunds


def test_transfer_moves_money():
    ana, ben = Account("ana", 100), Account("ben", 5)
    ana.transfer_to(ben, 40)
    assert ana.balance == 60
    assert ben.balance == 45


def test_transfer_is_in_both_histories():
    ana, ben = Account("ana", 100), Account("ben")
    ana.transfer_to(ben, 40)
    assert ana.history[-1][1] == 40
    assert ben.history[-1][1] == 40
    assert len(ana.history) == 1
    assert len(ben.history) == 1


def test_transfer_whole_balance():
    ana, ben = Account("ana", 100), Account("ben")
    ana.transfer_to(ben, 100)
    assert (ana.balance, ben.balance) == (0, 100)


def test_not_enough_money_changes_nothing():
    ana, ben = Account("ana", 10), Account("ben", 5)
    with pytest.raises(InsufficientFunds):
        ana.transfer_to(ben, 20)
    assert (ana.balance, ben.balance) == (10, 5)
    assert ana.history == [] and ben.history == []


@pytest.mark.parametrize("amount", [0, -5])
def test_bad_amount_changes_nothing(amount):
    ana, ben = Account("ana", 10), Account("ben", 5)
    with pytest.raises(ValueError):
        ana.transfer_to(ben, amount)
    assert (ana.balance, ben.balance) == (10, 5)
    assert ana.history == [] and ben.history == []


def test_deposit_and_withdraw_unchanged():
    account = Account("ana", 100)
    account.deposit(50)
    account.withdraw(30)
    assert account.history == [("deposit", 50), ("withdraw", 30)]
