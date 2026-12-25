import unittest

from extractors.utils import limit_caption


class CaptionTests(unittest.TestCase):
    def test_length_limit_includes_ellipsis(self):
        self.assertEqual(limit_caption("a" * 41), "a" * 39 + "…")
        self.assertEqual(limit_caption("a" * 40), "a" * 40)

    def test_two_explicit_lines(self):
        self.assertEqual(limit_caption("first\nsecond\nthird"), "first\nsecond…")
        self.assertIsNone(limit_caption("  "))
