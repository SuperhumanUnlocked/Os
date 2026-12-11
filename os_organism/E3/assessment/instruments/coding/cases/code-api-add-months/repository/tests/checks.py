import unittest

from solution import add_months


class PublicTests(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(add_months("2024-01-31", 1), "2024-02-29")

    def test_plain(self):
        self.assertEqual(add_months("2024-05-10", 2), "2024-07-10")


if __name__ == "__main__":
    unittest.main()
