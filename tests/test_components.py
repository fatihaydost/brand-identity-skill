"""The component registry (scripts/components.py) and the contract side that reads component names from it."""
import contextlib
import dataclasses
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
EXAMPLE = os.path.join(ROOT, "skills", "brand-identity", "templates", "identity.example.json")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, HERE)

import brand  # noqa: E402
import components  # noqa: E402
import fake_components as fake  # noqa: E402
import identitylib  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
