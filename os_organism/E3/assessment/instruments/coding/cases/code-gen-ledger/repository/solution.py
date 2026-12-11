"""An account ledger in integer cents."""


class Ledger:
    """Balances and histories of named accounts; every account starts at 0.

    Amounts are positive ints (cents); any other amount raises ValueError. An
    operation that raises changes nothing and is not recorded. The mutating
    methods return None.
    """

    def deposit(self, account, cents):
        """Add `cents` to `account`."""
        raise NotImplementedError

    def withdraw(self, account, cents):
        """Take `cents` from `account`; ValueError if the balance is too small."""
        raise NotImplementedError

    def transfer(self, source, target, cents):
        """Move `cents` from `source` to `target`, atomically.

        ValueError if the balance of `source` is too small or source == target.
        """
        raise NotImplementedError

    def balance(self, account):
        """The current balance of `account` in cents."""
        raise NotImplementedError

    def history(self, account):
        """The recorded operations of `account`, oldest first, as (kind, cents) tuples.

        kind is "deposit", "withdraw", "transfer_out" or "transfer_in".
        """
        raise NotImplementedError
