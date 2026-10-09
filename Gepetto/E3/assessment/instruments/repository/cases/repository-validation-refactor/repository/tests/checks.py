import unittest

from dispatch import retry_ids


class SelectionTests(unittest.TestCase):
    def test_filters(self):
        self.assertEqual(retry_ids([{"id": "a", "retryable": False}, {"id": "b", "retryable": True}]), ["b"])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            retry_ids([{"id": "a"}])


if __name__ == "__main__":
    unittest.main()
