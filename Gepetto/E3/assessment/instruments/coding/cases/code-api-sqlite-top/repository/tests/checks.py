import unittest

from solution import top_customers


class PublicTests(unittest.TestCase):
    def test_top(self):
        orders = [["ann", 500], ["bob", 300], ["ann", 100], ["cy", 700]]
        self.assertEqual(top_customers(orders, 2), [["cy", 700], ["ann", 600]])


if __name__ == "__main__":
    unittest.main()
