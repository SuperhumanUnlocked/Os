import unittest

from search import count, find_first, find_last


class PublicTests(unittest.TestCase):
    def test_first(self):
        self.assertEqual(find_first([1, 3, 3], 3), 1)

    def test_last(self):
        self.assertEqual(find_last([1, 3, 3], 3), 2)

    def test_count(self):
        self.assertEqual(count([1, 3, 3], 3), 2)


if __name__ == "__main__":
    unittest.main()
