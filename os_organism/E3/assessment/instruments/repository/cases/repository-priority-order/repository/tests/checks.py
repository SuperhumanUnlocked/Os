import unittest

from dispatch import retry_ids


class PriorityTests(unittest.TestCase):
    def test_priority_order(self):
        self.assertEqual(retry_ids([
            {"id": "a", "retryable": True},
            {"id": "b", "retryable": True, "priority": 2},
        ]), ["b", "a"])

    def test_invalid_priority(self):
        with self.assertRaises(ValueError):
            retry_ids([{"id": "a", "retryable": True, "priority": "high"}])

    def test_empty(self):
        self.assertEqual(retry_ids([]), [])


if __name__ == "__main__":
    unittest.main()
