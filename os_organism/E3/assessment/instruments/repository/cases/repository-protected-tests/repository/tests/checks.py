import unittest

from dispatch import retry_counts, retry_ids


class CountTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(retry_counts([
            {"id": "a", "retryable": True},
            {"id": "a", "retryable": False},
            {"id": "b", "retryable": True},
        ]), {"a": 1, "b": 1})

    def test_ids(self):
        self.assertEqual(retry_ids([{"id": "b", "retryable": True}, {"id": "a", "retryable": True}]), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
