import unittest

from series import cumulative, moving_average


class PublicTests(unittest.TestCase):
    def test_pairs(self):
        self.assertEqual(moving_average([1, 2, 3, 4], 2), [1.5, 2.5, 3.5])

    def test_cumulative(self):
        self.assertEqual(cumulative([1, 2, 3]), [1, 3, 6])


if __name__ == "__main__":
    unittest.main()
