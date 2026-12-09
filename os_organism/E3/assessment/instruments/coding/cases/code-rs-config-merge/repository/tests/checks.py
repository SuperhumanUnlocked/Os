import unittest

from config import merge


class PublicTests(unittest.TestCase):
    def test_nested(self):
        self.assertEqual(merge({"a": {"x": 1, "y": 2}}, {"a": {"y": 3}}), {"a": {"x": 1, "y": 3}})

    def test_lists_replace(self):
        self.assertEqual(merge({"l": [1, 2]}, {"l": [3]}), {"l": [3]})

    def test_delete(self):
        self.assertEqual(merge({"a": 1, "b": 2}, {"a": None}), {"b": 2})


if __name__ == "__main__":
    unittest.main()
