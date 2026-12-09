import unittest

from unique import dedupe


class PublicTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(dedupe([3, 1, 3, 2, 1]), [3, 1, 2])

    def test_key(self):
        self.assertEqual(dedupe(["a", "A", "b"], key=str.lower), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
