import unittest

from solution import slugify


class PublicTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("  many   spaces  "), "many-spaces")
        self.assertEqual(slugify("already-a-slug"), "already-a-slug")
        self.assertEqual(slugify("a--b__c"), "a-b-c")
        self.assertEqual(slugify("Version 2.0"), "version-2-0")

    def test_accents(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")

    def test_nothing_left(self):
        self.assertEqual(slugify(""), "")
        self.assertEqual(slugify("!!!"), "")

    def test_max_length(self):
        self.assertEqual(slugify("long title here", max_length=10), "long-title")
        self.assertEqual(slugify("long title here", max_length=7), "long")
        self.assertEqual(slugify("abcdefgh", max_length=5), "abcde")
        self.assertEqual(slugify("short", max_length=50), "short")


if __name__ == "__main__":
    unittest.main()
