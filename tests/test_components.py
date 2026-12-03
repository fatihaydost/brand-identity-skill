"""The component registry (scripts/components.py) and the contract side that reads component names from it."""
import contextlib
import dataclasses
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
EXAMPLE = os.path.join(ROOT, "skills", "brand-identity", "templates", "identity.example.json")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bench_build  # noqa: E402
import brand  # noqa: E402
import components  # noqa: E402
import draft_sync  # noqa: E402
import fake_components as fake  # noqa: E402
import identitylib  # noqa: E402
import pipeline  # noqa: E402


def example():
    with open(EXAMPLE, encoding="utf-8") as fh:
        return json.load(fh)


class Registry(unittest.TestCase):
    def test_builtins_and_their_orders(self):
        self.assertEqual(components.names(), ("logo", "type", "palette"))
        self.assertEqual([s.name for s in components.ordered("build")], ["palette", "type", "logo"])
        self.assertEqual([s.name for s in components.ordered("check")], ["type", "logo", "palette"])
        self.assertEqual([s.name for s in components.ordered("kit")], ["logo", "palette", "type"])
        self.assertEqual(components.finding_components(),
                         ("logo", "type", "palette", "cohesion", "card", "kit", "site"))

    def test_register_and_unregister(self):
        with fake.registered(fake.SWATCHBOOK):
            self.assertEqual(components.names(), ("logo", "type", "palette", "swatchbook"))
            self.assertEqual(identitylib.COMPONENTS, components.names())  # live, not a snapshot
            self.assertIn("swatchbook", identitylib.FINDING_COMPONENTS)
        self.assertEqual(components.names(), ("logo", "type", "palette"))

    def test_refusals(self):
        for bad in ("Logo2", "card", "logo"):  # bad pattern, reserved, duplicate
            with self.assertRaises(ValueError):
                components.register(components.ComponentSpec(name=bad))
        with self.assertRaises(ValueError):
            components.register(components.ComponentSpec(name="x", stage="later"))
        with self.assertRaises(ValueError):
            components.unregister("logo")

    def test_a_system_component_is_not_a_set_component(self):
        with fake.registered(components.ComponentSpec(name="swatchdoc", stage="system")):
            self.assertNotIn("swatchdoc", components.names())
            self.assertIn("swatchdoc", components.names(None))


class Contract(unittest.TestCase):
    def test_init_and_brief_take_a_registered_component(self):
        with fake.registered(fake.SWATCHBOOK), tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = brand.main(["init", "Ferrow", "--sets", "1", "--root", tmp, "--state", "swatchbook=none"])
            self.assertEqual(rc, 0)
            with open(os.path.join(tmp, "ferrow", "brief.json"), encoding="utf-8") as fh:
                brief = json.load(fh)
            with open(os.path.join(tmp, "ferrow", "sets", "A", "identity.json"), encoding="utf-8") as fh:
                ident = json.load(fh)
            self.assertEqual(brief["components"]["swatchbook"], "none")
            self.assertEqual(ident["components"]["swatchbook"]["status"], "not_applicable")
            self.assertEqual(identitylib.brief_problems(brief), [])

    def test_the_component_must_be_in_the_identity_and_its_hook_validates(self):
        hook = lambda data, need: need(isinstance(data.get("swatchbook"), dict), "swatchbook", "must be an object")  # noqa: E731
        with fake.registered(dataclasses.replace(fake.SWATCHBOOK, validate=hook)):
            d = example()
            self.assertEqual([p.path for p in identitylib.identity_problems(d)], ["components.swatchbook"])
            d["components"]["swatchbook"] = identitylib.component_entry("new", None)
            self.assertEqual([p.path for p in identitylib.identity_problems(d)], ["swatchbook"])
            d["swatchbook"] = {}
            self.assertEqual(identitylib.identity_problems(d), [])

    def test_unregistered_name_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                brand.main(["init", "Ferrow", "--root", tmp, "--state", "swatchbook=new"])


class BuildHooks(unittest.TestCase):
    """build_set runs the registered build hooks in their build order (no browser: fixture fonts, offline draft)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def state(self, spec):
        with fake.registered(spec):
            work = fake.init_work(self.tmp, sets=1)
            rec = draft_sync.sync(work)[0]
            return pipeline.build_set(work, rec, fake.entry(work, "A"), draft_sync.read_brief(work)[0])

    def test_a_registered_build_hook_adds_its_findings_after_the_builtins(self):
        seen = {}

        def build(ctx):
            seen["palette"] = ctx.palette is not None
            seen["logo"] = os.path.isdir(os.path.join(ctx.set_dir, "logo", "build"))
            return [identitylib.finding("swatchbook.note", "swatchbook", "warn", "noted")]
        st = self.state(dataclasses.replace(fake.SWATCHBOOK, build=build))
        self.assertEqual(seen, {"palette": True, "logo": True})
        self.assertIn("swatchbook.note", [f["id"] for f in st["findings"]])

    def test_rank_puts_a_hook_before_the_palette(self):
        seen = {}
        build = lambda ctx: seen.update(palette=ctx.palette) or []  # noqa: E731
        self.state(dataclasses.replace(fake.SWATCHBOOK, build=build, rank={"build": 5}))
        self.assertIsNone(seen["palette"])

    def test_a_hook_that_raises_is_that_components_gate(self):
        def build(ctx):
            raise RuntimeError("boom")
        st = self.state(dataclasses.replace(fake.SWATCHBOOK, build=build))
        gate = [f for f in st["findings"] if f["id"] == "swatchbook.error"]
        self.assertEqual((gate[0]["severity"], gate[0]["component"]), ("gate", "swatchbook"))
        self.assertTrue(os.path.isfile(os.path.join(st["dir"], "palette.json")))     # the others were built


class Mix(unittest.TestCase):
    @staticmethod
    def by_id():
        return {s["identity"]["set"]["id"]: s for s in bench_build.offline_draft(2)["sets"]}

    def test_mix_copies_what_each_component_owns(self):
        by_id = self.by_id()
        by_id["A"]["wordmark_detail_svg"] = "<svg/>"
        d = pipeline.mix_entry(by_id, {"logo": "A", "palette": "B"}, "D")
        self.assertEqual(d["identity"]["logo"], by_id["A"]["identity"]["logo"])
        self.assertEqual(d["wordmark_detail_svg"], "<svg/>")
        self.assertEqual(d["palette"], by_id["B"]["palette"])
        self.assertEqual(d["identity"]["palette_build"], by_id["B"]["identity"].get("palette_build"))
        self.assertEqual((d["identity"]["set"]["id"], d["identity"]["set"]["recommended"]), ("D", False))
        self.assertIsNot(d["identity"]["logo"], by_id["A"]["identity"]["logo"])

    def test_mix_takes_a_registered_component(self):
        with fake.registered(fake.SWATCHBOOK):
            by_id = self.by_id()
            by_id["B"]["identity"]["swatchbook"] = {"n": 1}
            self.assertEqual(pipeline.mix_entry(by_id, {"logo": "A", "swatchbook": "B"}, "D")["identity"]["swatchbook"],
                             {"n": 1})


if __name__ == "__main__":
    unittest.main()
