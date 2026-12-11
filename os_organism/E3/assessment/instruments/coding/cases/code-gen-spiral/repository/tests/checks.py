import unittest

from solution import spiral


class PublicTests(unittest.TestCase):
    def test_square(self):
        self.assertEqual(spiral([[1, 2, 3], [4, 5, 6], [7, 8, 9]]), [1, 2, 3, 6, 9, 8, 7, 4, 5])

    def test_empty(self):
        self.assertEqual(spiral([]), [])


if __name__ == "__main__":
    unittest.main()
