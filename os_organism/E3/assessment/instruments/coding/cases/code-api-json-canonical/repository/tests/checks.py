import unittest

from solution import canonical


class PublicTests(unittest.TestCase):
    def test_sorted(self):
        self.assertEqual(canonical({"b": 1, "a": [1, 2]}), '{"a":[1,2],"b":1}')

    def test_set(self):
        self.assertEqual(canonical({3, 1, 2}), "[1,2,3]")


if __name__ == "__main__":
    unittest.main()
