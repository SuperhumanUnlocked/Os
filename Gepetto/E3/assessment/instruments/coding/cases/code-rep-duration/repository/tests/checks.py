import unittest

from duration import format_duration, parse_duration


class PublicTests(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(parse_duration("2m"), 120)

    def test_format(self):
        self.assertEqual(format_duration(120), "2m")


if __name__ == "__main__":
    unittest.main()
