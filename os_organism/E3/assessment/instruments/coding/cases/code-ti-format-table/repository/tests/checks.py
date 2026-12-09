import unittest

from solution import render


class PublicTests(unittest.TestCase):
    def test_text_and_numbers(self):
        self.assertEqual(render(["name", "qty"], [["apple", 3], ["kiwi", 12]]),
                         "name  | qty\n------+----\napple |   3\nkiwi  |  12")

    def test_numeric_first_column(self):
        self.assertEqual(render(["id", "note"], [[7, "ok"], [100, "needs review"]]),
                         "id  | note\n----+-------------\n  7 | ok\n100 | needs review")

    def test_floats(self):
        self.assertEqual(render(["v"], [[1.5], [10.25]]), "v\n-----\n  1.5\n10.25")

    def test_no_rows(self):
        self.assertEqual(render(["x"], []), "x\n-")

    def test_row_length(self):
        with self.assertRaises(ValueError):
            render(["a", "b"], [[1]])


if __name__ == "__main__":
    unittest.main()
