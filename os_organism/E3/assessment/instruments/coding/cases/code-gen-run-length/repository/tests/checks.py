import unittest

from solution import decode, encode


class PublicTests(unittest.TestCase):
    def test_encode(self):
        self.assertEqual(encode("aaab"), "a3b1")
        self.assertEqual(encode(""), "")

    def test_decode(self):
        self.assertEqual(decode("a3b1"), "aaab")

    def test_malformed(self):
        with self.assertRaises(ValueError):
            decode("a")


if __name__ == "__main__":
    unittest.main()
