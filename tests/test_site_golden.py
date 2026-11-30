"""The site tool (scripts/site_palette.py) against golden JSON captured from the af7ba40 code on the fixture pages.

Re-capture (always from the af7ba40 code, never from the working tree): python tools/capture_site_golden.py
Skipped when the golden was captured on another platform or with another browser build.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import capture_site_golden as G  # noqa: E402

TOOL = os.path.join(ROOT, "skills", "brand-identity", "scripts", "site_palette.py")


class SiteGolden(unittest.TestCase):
    def golden(self, name):
        with open(os.path.join(G.GOLDEN, f"{name}.json"), encoding="utf-8") as fh:
            return json.load(fh)["result"]

    def run_golden(self, name):
        with open(os.path.join(G.GOLDEN, f"{name}.json"), encoding="utf-8") as fh:
            meta = json.load(fh)["_meta"]
        browser = os.path.expanduser(meta["browser"])
        why = f"golden captured with {meta['browser_version']} on {meta['platform']}"
        if meta["platform"] != sys.platform or not os.path.isfile(browser):
            self.skipTest(why)
        if G.browser_version(browser) != meta["browser_version"]:
            self.skipTest(why)
        case = next(c for c in G.CASES if c.name == name)
        tmp = tempfile.mkdtemp(prefix="bi-golden-")
        try:
            return G.capture_case(case, TOOL, browser, os.path.join(tmp, "out"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_extract_cafe(self):
        self.assertEqual(self.run_golden("extract-cafe"), self.golden("extract-cafe"))

    def test_apply_cafe_palette(self):
        self.assertEqual(self.run_golden("apply-cafe-palette"), self.golden("apply-cafe-palette"))

    def test_apply_darkable_dark(self):
        self.assertEqual(self.run_golden("apply-darkable-dark"), self.golden("apply-darkable-dark"))

    def test_competitors_walls(self):
        self.assertEqual(self.run_golden("competitors-walls"), self.golden("competitors-walls"))

    def test_identity_site(self):
        self.assertEqual(self.run_golden("identity-site"), self.golden("identity-site"))

    def test_extract_svg_logo(self):
        self.assertEqual(self.run_golden("extract-svg-logo"), self.golden("extract-svg-logo"))


if __name__ == "__main__":
    unittest.main()
