import unittest

from solution import customer_totals


class PublicTests(unittest.TestCase):
    def test_simple(self):
        text = "customer,amount,note\nann,1.50,\nbob,2.00,first\nann,0.25,again\n"
        self.assertEqual(customer_totals(text), [["ann", "1.75"], ["bob", "2.00"]])


if __name__ == "__main__":
    unittest.main()
