import unittest

from solution import Ledger


class PublicTests(unittest.TestCase):
    def test_deposit_and_withdraw(self):
        ledger = Ledger()
        ledger.deposit("a", 500)
        ledger.withdraw("a", 200)
        self.assertEqual(ledger.balance("a"), 300)
        self.assertEqual(ledger.history("a"), [("deposit", 500), ("withdraw", 200)])

    def test_overdraft(self):
        ledger = Ledger()
        with self.assertRaises(ValueError):
            ledger.withdraw("a", 1)


if __name__ == "__main__":
    unittest.main()
