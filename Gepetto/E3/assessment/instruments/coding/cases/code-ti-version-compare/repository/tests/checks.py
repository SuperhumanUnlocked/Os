import unittest

from solution import compare


class PublicTests(unittest.TestCase):
    def test_equal(self):
        self.assertEqual(compare("1.2.3", "1.2.3"), 0)
        self.assertEqual(compare("1.2", "1.2.0"), 0)

    def test_numeric(self):
        self.assertEqual(compare("1.2.10", "1.2.9"), 1)
        self.assertEqual(compare("2.0", "10.0"), -1)

    def test_prerelease(self):
        self.assertEqual(compare("1.0.0-rc1", "1.0.0"), -1)
        self.assertEqual(compare("1.0.0", "1.0.0-rc1"), 1)
        self.assertEqual(compare("1.0.0-alpha1", "1.0.0-beta1"), -1)
        self.assertEqual(compare("1.0.0-rc2", "1.0.0-rc10"), -1)
        self.assertEqual(compare("1.0.0-rc2", "1.0.0-rc2"), 0)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            compare("1.x", "1.0")


if __name__ == "__main__":
    unittest.main()
