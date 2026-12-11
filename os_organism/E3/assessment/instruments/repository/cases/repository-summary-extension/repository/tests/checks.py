import unittest


class SummaryTests(unittest.TestCase):
    def test_ids(self):
        from dispatch import retry_ids
        self.assertEqual(retry_ids([{"id": "b", "retryable": True}, {"id": "a", "retryable": False}]), ["b"])

    def test_summary(self):
        from dispatch import retry_summary
        self.assertEqual(retry_summary([{"id": "b", "retryable": True}, {"id": "a", "retryable": False}]),
                         {"total": 2, "retryable": ["b"], "blocked": ["a"]})


if __name__ == "__main__":
    unittest.main()
