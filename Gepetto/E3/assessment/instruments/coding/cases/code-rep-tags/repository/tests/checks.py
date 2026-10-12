import unittest

from tags import add_tag


class PublicTests(unittest.TestCase):
    def test_fresh_default(self):
        self.assertEqual(add_tag("x"), ["x"])
        self.assertEqual(add_tag("y"), ["y"])

    def test_argument_unchanged(self):
        tags = ["a"]
        self.assertEqual(add_tag("b", tags), ["a", "b"])
        self.assertEqual(tags, ["a"])


if __name__ == "__main__":
    unittest.main()
