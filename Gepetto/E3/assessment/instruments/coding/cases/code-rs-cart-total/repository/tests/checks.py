import unittest

from cart import total


class PublicTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(total([["pen", "1.25", 2], ["pad", "3.10", 1]]), "5.60")

    def test_flat5(self):
        self.assertEqual(total([["pen", "1.25", 2]], "FLAT5"), "0.00")

    def test_save10(self):
        self.assertEqual(total([["book", "20.00", 1]], "SAVE10"), "18.00")


if __name__ == "__main__":
    unittest.main()
