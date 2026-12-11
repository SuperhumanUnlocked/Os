import unittest

from solution import order


class PublicTests(unittest.TestCase):
    def test_chain(self):
        self.assertEqual(order({"b": ["a"], "c": ["b"]}), ["a", "b", "c"])

    def test_cycle(self):
        with self.assertRaises(ValueError):
            order({"a": ["b"], "b": ["a"]})


if __name__ == "__main__":
    unittest.main()
