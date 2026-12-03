"""The target registry (scripts/targets.py): the kit's outputs and which paths each one owns (no browser)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "skills", "brand-identity", "scripts"))

import targets  # noqa: E402


class Registry(unittest.TestCase):
    def test_builtin_kit_targets(self):
        self.assertEqual(targets.names("kit"), ("pages", "fonts", "tokens", "logo"))
        self.assertEqual(targets.names("build"), ())

    def test_owns(self):
        pages, fonts = targets.get("pages"), targets.get("fonts")
        self.assertTrue(targets.owns(pages, "pages/01.png"))
        self.assertTrue(targets.owns(pages, "ferrow-guidelines.pdf"))
        self.assertFalse(targets.owns(pages, "notes/x-guidelines.pdf"))
        self.assertFalse(targets.owns(pages, "pages"))
        self.assertTrue(targets.owns(fonts, "fonts.md"))
        self.assertFalse(targets.owns(fonts, "tokens/fonts.md"))

    def test_refusals(self):
        for bad in ("Pages2", "pages"):  # bad pattern, duplicate
            with self.assertRaises(ValueError):
                targets.register(targets.TargetSpec(name=bad))
        with self.assertRaises(ValueError):
            targets.register(targets.TargetSpec(name="x", phase="later"))
        with self.assertRaises(ValueError):
            targets.unregister("pages")
        with self.assertRaises(KeyError):
            targets.unregister("nothing-here")
        self.assertEqual(targets.names("kit"), ("pages", "fonts", "tokens", "logo"))


if __name__ == "__main__":
    unittest.main()
