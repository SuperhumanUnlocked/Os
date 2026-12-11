import unittest

from solution import parse


class PublicTests(unittest.TestCase):
    def test_line(self):
        line = '2024-05-01T12:00:00Z WARN disk=sda1 used=97 msg="disk almost full"'
        self.assertEqual(parse([line]), [{"time": "2024-05-01T12:00:00Z", "level": "WARN",
                                          "fields": {"disk": "sda1", "used": "97", "msg": "disk almost full"}}])

    def test_skip(self):
        self.assertEqual(parse(["not a log line"]), [])


if __name__ == "__main__":
    unittest.main()
