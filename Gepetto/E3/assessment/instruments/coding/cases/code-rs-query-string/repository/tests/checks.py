import unittest

from query import build_query


class PublicTests(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(build_query({"b": "x y", "a": 1, "c": None}), "a=1&b=x%20y")

    def test_list(self):
        self.assertEqual(build_query({"tag": ["a", "b"]}), "tag=a&tag=b")


if __name__ == "__main__":
    unittest.main()
