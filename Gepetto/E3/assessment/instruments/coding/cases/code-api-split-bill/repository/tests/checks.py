import unittest

from solution import split_bill


class PublicTests(unittest.TestCase):
    def test_thirds(self):
        self.assertEqual(split_bill("100.00", 3), ["33.34", "33.33", "33.33"])

    def test_bad_people(self):
        with self.assertRaises(ValueError):
            split_bill("1.00", 0)


if __name__ == "__main__":
    unittest.main()
