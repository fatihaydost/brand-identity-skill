"""The site tool (scripts/site_palette.py) against golden JSON captured on the fixture pages from a committed code ref
(_meta.code: b964bbe, P6, under Chrome 159; first af7ba40 under Chrome 158).

Re-capture (from a committed ref, never from the working tree): python tools/capture_site_golden.py --code REF
Runs when the browser has the same major version as the one the golden was captured with (159 == 159) and compares
the output exactly; skipped (with the reason) on another platform or another major version.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import capture_site_golden as G  # noqa: E402

TOOL = os.path.join(ROOT, "skills", "brand-identity", "scripts", "site_palette.py")


def _major(version):
    m = re.search(r"(\d+)\.\d+", version or "")
    return m.group(1) if m else None


def version_skip(captured, installed):
    """None when the installed browser has the captured major version, else the skip reason."""
    a, b = _major(captured), _major(installed)
    if a is None or a != b:
        return (f"golden captured with {captured} (major {a}); installed browser is "
                f"{installed.strip() or 'unknown'} (major {b})")
    return None


def machine_skip(captured, here):
    """None on the machine that captured the golden, else the skip reason (fonts and rasteriser differ elsewhere)."""
    if not captured or not here or captured != here:
        return (f"golden captured on another machine ({captured or 'unstamped'}; this one is {here or 'unknown'}): "
                "its fonts and rasteriser change the measurements")
    return None


class VersionGate(unittest.TestCase):
    """The golden runs within the Chrome major it was captured with; another major skips with the reason."""

    def test_same_major_runs(self):
        self.assertIsNone(version_skip("Google Chrome 158.0.8127.88", "Google Chrome 158.0.8200.12 "))
        self.assertIsNone(version_skip("Google Chrome 158.0.8127.88", "Google Chrome 158.0.8127.88"))

    def test_other_major_skips_with_both_versions(self):
        why = version_skip("Google Chrome 158.0.8127.88", "Google Chrome 159.0.8300.1")
        self.assertIn("158", why)
        self.assertIn("159", why)
        self.assertIn("major", why)

    def test_unreadable_version_skips(self):
        self.assertIsNotNone(version_skip("Google Chrome 158.0.8127.88", ""))


class MachineGate(unittest.TestCase):
    """The golden also depends on the capturing machine's fonts and rasteriser: another machine skips (CI too)."""

    def test_same_machine_runs(self):
        self.assertIsNone(machine_skip("a1b2c3d4e5f6", "a1b2c3d4e5f6"))

    def test_other_machine_skips_with_the_reason(self):
        why = machine_skip("a1b2c3d4e5f6", "0f0f0f0f0f0f")
        self.assertIn("another machine", why)

    def test_unstamped_golden_or_unknown_machine_skips(self):
        self.assertIsNotNone(machine_skip(None, "a1b2c3d4e5f6"))
        self.assertIsNotNone(machine_skip("a1b2c3d4e5f6", ""))

    def test_machine_id_is_a_short_stable_hash(self):
        a, b = G.machine_id(), G.machine_id()
        self.assertEqual(a, b)
        self.assertRegex(a, r"^([0-9a-f]{12})?$")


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
        why = machine_skip(meta.get("machine"), G.machine_id())
        if why:
            self.skipTest(why)
        why = version_skip(meta["browser_version"], G.browser_version(browser))
        if why:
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
