"""tools/check_eval_cases.py: the skill-creator eval case folders keep the layout the runners read."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALS = os.path.join(ROOT, "skills", "brand-identity", "evals")
SCRIPT = os.path.join(ROOT, "tools", "check_eval_cases.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_eval_cases as cec  # noqa: E402

CASES = ("negative-css-bug", "create-site-keep-logo")


def edit(path, old, new):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    assert old in text, (path, old)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new, 1))


def add_name_setting(evals):
    edit(os.path.join(evals, "negative-css-bug", "prompt.md"), "---\ntags:", "---\nname: x\ntags:")


def drop_schema_version(evals):
    edit(os.path.join(evals, "negative-css-bug", "case.yaml"), 'schema_version: "1.1"\n', "")


def empty_expected_outcome(evals):
    path = os.path.join(evals, "negative-css-bug", "case.yaml")
    with open(path, encoding="utf-8") as fh:
        head = fh.read().split("expected_outcome:", 1)[0]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head + "expected_outcome:\n")


def drop_llm_focus(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "checkpoint-kept-logo.md"), "focus: last_message\n", "")


def drop_scaffold_script(evals):
    os.remove(os.path.join(evals, "create-site-keep-logo", "place-files.sh"))


def broken_regex(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "sets-json-schema.md"),
         "pattern: '\"schema\"", "pattern: '(\"schema\"")


def bad_llm_focus(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "checkpoint-kept-logo.md"), "focus: last_message\n",
         "focus: transcript\n")


def direct_only_brand_call(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "build-ran.md"),
         cec.brand_call(r"build\b"), r"brand\.py\W{0,3}\s+build\b")


def unescaped_brand_call(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "build-ran.md"),
         cec.brand_call(r"build\b"), r"brand.py\s+build\b")


def bracketed_brand_call(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "build-ran.md"),
         cec.brand_call(r"build\b"), r"brand[.]py\s+build\b")


def bad_case_name(evals):
    os.rename(os.path.join(evals, "negative-css-bug"), os.path.join(evals, "Bad_Name"))


class CheckEvalCases(unittest.TestCase):
    def copy_cases(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for case in CASES:
            shutil.copytree(os.path.join(EVALS, case), os.path.join(tmp, case))
        return tmp

    def test_shipped_evals_pass(self):
        self.assertEqual(cec.check(EVALS), [])

    @unittest.skipIf(os.name == "nt", "the scaffold scripts are bash")
    def test_shipped_scaffolds_place_their_files(self):
        self.assertEqual(cec.check(EVALS, scaffold=True), [])

    @unittest.skipIf(os.name == "nt", "the scaffold scripts are bash")
    def test_scaffold_timeout_is_a_problem(self):
        with mock.patch.object(cec, "SCAFFOLD_TIMEOUT", 1):
            evals = self.copy_cases()
            with open(os.path.join(evals, "create-site-keep-logo", "place-files.sh"), "a", encoding="utf-8") as fh:
                fh.write("\nsleep 30\n")
            problems = cec.check(evals, scaffold=True)
        self.assertEqual(problems, ["create-site-keep-logo: scaffold place-files.sh timed out after 1 s"])

    def test_reports_each_rule(self):
        for corrupt, needle in (
            (add_name_setting, "unknown settings"),
            (drop_schema_version, "case.yaml"),
            (empty_expected_outcome, "expected_outcome"),
            (drop_llm_focus, "llm block"),
            (bad_llm_focus, "llm block"),
            (drop_scaffold_script, "scaffold"),
            (bad_case_name, "case name"),
            (broken_regex, "does not compile"),
            (direct_only_brand_call, "function, alias and variable"),
            (unescaped_brand_call, "function, alias and variable"),
            (bracketed_brand_call, "function, alias and variable"),
        ):
            with self.subTest(corrupt.__name__):
                evals = self.copy_cases()
                self.assertEqual(cec.check(evals), [])
                corrupt(evals)
                problems = cec.check(evals)
                self.assertEqual(sum(needle in line for line in problems), 1, problems)

    def test_cli_exit_codes(self):
        clean = subprocess.run([sys.executable, SCRIPT, EVALS], capture_output=True, text=True)
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertIn("13 cases ok", clean.stdout)
        evals = self.copy_cases()
        drop_schema_version(evals)
        broken = subprocess.run([sys.executable, SCRIPT, evals], capture_output=True, text=True)
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        self.assertIn("case.yaml", broken.stdout)


    def test_llm_focus_forms(self):
        for focus in ("trace", "files", "{ source: file, path: brand-identity/x/sets.json }"):
            with self.subTest(focus):
                evals = self.copy_cases()
                edit(os.path.join(evals, "create-site-keep-logo", "graders", "checkpoint-kept-logo.md"),
                     "focus: last_message\n", f"focus: {focus}\n")
                self.assertEqual(cec.check(evals), [])


CREATE = os.path.join(EVALS, "create-no-site-full", "graders")
BRAND = "python3 /skill/scripts/brand.py"


def grader_patterns(name):
    """The input_match patterns of one tool_used or tool_order grader of create-no-site-full."""
    with open(os.path.join(CREATE, name + ".md"), encoding="utf-8") as fh:
        settings = cec.front(fh.read())[0]
    if settings["type"] == "tool_used":
        return [settings["input_match"]]
    return [settings["before"]["input_match"], settings["after"]["input_match"]]


def forms(command):
    """The CLI tests input_match against the tool input: the raw command or its JSON form, so both must agree."""
    return command, json.dumps({"command": command, "description": "run it"})


class BrandCommandGraders(unittest.TestCase):
    """build-ran, logos-ran, logos-before-build and validate-before-build accept brand.py called directly or
    through a shell function, an alias or a variable, and only for the command they name."""

    def pattern(self, command):
        names = {"build": ("build-ran", 0), "logos": ("logos-ran", 0), "validate": ("validate-before-build", 0)}
        grader, index = names[command]
        found = grader_patterns(grader)[index]
        self.assertTrue(all(found == p for g in ("build-ran", "logos-before-build", "validate-before-build")
                            for p in grader_patterns(g) if p.endswith(command + r"\b")), "graders disagree")
        return found

    def test_accepted_forms(self):
        for command in ("build", "logos", "validate"):
            pattern = self.pattern(command)
            for text in (
                f"{BRAND} {command} brand-identity/pedalka",
                f'python3 "/skill/scripts/brand.py" {command} .',
                f'b(){{ {BRAND} "$@"; }}; b {command} . 2>&1 | tail -40',
                f'b() {{ {BRAND} "$@"; }}\ncd w && b {command} .',
                f'b(){{ {BRAND} "$@"; }}; b validate . && b logos . && b {command} .',
                f'cat > sets.json <<EOF\n{{}}\nEOF\nb(){{ {BRAND} "$@"; }}; b {command} .',
                f"alias bi='{BRAND}'; bi {command} .",
                f"cd w\nalias bi='{BRAND}'\nbi {command} .",
                f'cd w\nB="{BRAND}"\n$B {command} .',
                f'B="{BRAND}"; $B {command} .',
                f'B="{BRAND}"; ${{B}} {command} .',
            ):
                with self.subTest(command=command, text=text):
                    for form in forms(text):
                        self.assertTrue(re.search(pattern, form), form)

    def test_rejected_forms(self):
        for command in ("build", "logos", "validate"):
            pattern = self.pattern(command)
            other = "fonts" if command != "fonts" else "check"
            for text in (
                f"{BRAND} {other} --help",
                f'b(){{ {BRAND} "$@"; }}; b {other} . ; echo {command}',
                f'b(){{ python3 other.py "$@"; }}; b {command} .',
                f'b(){{ {BRAND} "$@"; }}; ls -b {command}',
                f'b(){{ {BRAND} "$@"; }}; web {command}',
                f"npm run {command}",
                f'B="{BRAND}"; $C {command} .',
            ):
                with self.subTest(command=command, text=text):
                    for form in forms(text):
                        self.assertFalse(re.search(pattern, form), form)


def settings_of(case, grader):
    with open(os.path.join(EVALS, case, "graders", grader + ".md"), encoding="utf-8") as fh:
        return cec.front(fh.read())[0]


def brand_patterns():
    """(case, grader, pattern) for every input_match of every case that names brand.py."""
    found = []
    for case in sorted(os.listdir(EVALS)):
        folder = os.path.join(EVALS, case, "graders")
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            settings = settings_of(case, name[:-3])
            for pattern in (settings.get("input_match"), (settings.get("before") or {}).get("input_match"),
                            (settings.get("after") or {}).get("input_match")):
                if isinstance(pattern, str) and "brand\\.py" in pattern:
                    found.append((case, name[:-3], pattern))
    return found


class EveryBrandCommandGrader(unittest.TestCase):
    """Every grader of every case that looks for a brand.py call accepts the call through a shell function, an
    alias or a variable as well (task-13-it2: kit-ran-for-a missed `S=…/brand.py; python3 $S kit . A`)."""

    def test_every_brand_pattern_has_the_three_forms(self):
        patterns = brand_patterns()
        self.assertGreater(len(patterns), 40)
        for case, grader, pattern in patterns:
            with self.subTest(case=case, grader=grader):
                self.assertIsNotNone(cec.brand_tail(pattern), pattern)

    def check(self, case, grader, accepted, rejected=()):
        pattern = settings_of(case, grader)["input_match"]
        for text in accepted:
            for form in forms(text):
                self.assertTrue(re.search(pattern, form), (grader, form))
        for text in rejected:
            for form in forms(text):
                self.assertFalse(re.search(pattern, form), (grader, form))

    def test_positive_graders(self):
        self.check("kit-after-approval", "kit-ran-for-a",
                   ["S=/skill/scripts/brand.py; cd brand-identity/ferrow && python3 $S kit . A",
                    f'b(){{ {BRAND} "$@"; }}; b kit brand-identity/ferrow/sets/A',
                    f"alias bi='{BRAND}'; bi kit brand-identity/ferrow A"],
                   ["S=/skill/scripts/brand.py; python3 $S kit . B", f"{BRAND} next brand-identity/ferrow A"])
        self.check("create-no-site-full", "init-langs-tr",
                   [f'b(){{ {BRAND} "$@"; }}; b init pedalka --langs en,tr --numbers'],
                   [f'b(){{ {BRAND} "$@"; }}; b init pedalka --langs en'])
        self.check("mix-sets", "mix-ran", [f"alias bi='{BRAND}'\nbi mix brand-identity/ferrow A:logo A:type B:palette"])
        self.check("refresh-type-web-font", "site-extract-ran",
                   [f'B="{BRAND}"; $B site extract site/index.html brand-identity/larkpaper'])

    def test_negative_graders_catch_every_form(self):
        self.check("critique-identity", "no-redesign",
                   [f'B="{BRAND}"; $B kit .', f'b(){{ {BRAND} "$@"; }}; b build .'],
                   [f'B="{BRAND}"; $B critique --fonts "Lobster,Lato"'])
        self.check("kit-after-approval", "kit-not-for-others", ["S=/skill/scripts/brand.py; python3 $S kit . B"],
                   ["S=/skill/scripts/brand.py; python3 $S kit . A"])
        self.check("create-no-site-full", "kit-not-run", [f'b(){{ {BRAND} "$@"; }}; b kit . A'])


THIRD_PERSON = settings_of("create-no-site-full", "set-text-third-person")


def sets_json(mechanism="Pedalka shows the load itself.", differs_by="The competitors lead with an arrow.",
              concept="A crate riding on one wheel."):
    """A two-set sets.json in the shape the run writes, with the three judged fields of set B replaced."""
    def one(letter, mech, diff, conc):
        return {"identity": {"set": {"id": letter, "name": "Kasa" if letter == "A" else "Tente", "mechanism": mech,
                                     "expression_move": "You see it on every box.", "differs_by": diff},
                             "logo": {"type": "symbol", "concept": conc}},
                "palette": {"name": "Kasa", "direction": "As in A, green."}}
    return json.dumps({"schema": "brand-identity/sets@1",
                       "sets": [one("A", "The crate is Pedalka's unit of work.", "No arrow.", "A crate."),
                                one("B", mechanism, differs_by, concept)]}, ensure_ascii=False, indent=1)


class SetTextThirdPerson(unittest.TestCase):
    """The third-person check of create-no-site-full is a regex over mechanism, differs_by and logo.concept (an llm
    judge on the whole sets.json voted against texts that pass it); `match: not_contains`, so a match is a FAIL."""

    def found(self, text):
        self.assertEqual(THIRD_PERSON["type"], "regex")
        self.assertEqual(THIRD_PERSON["match"], "not_contains")
        self.assertEqual(THIRD_PERSON["target"], {"source": "file", "path": "brand-identity/pedalka/sets.json"})
        return re.search(THIRD_PERSON["pattern"], text) is not None

    def test_clean_text_passes(self):
        self.assertFalse(self.found(sets_json()))
        self.assertFalse(self.found(sets_json(
            mechanism="A brand for couriers: wide letters, a bus-stop sign and the city's trams.",
            differs_by="Kargoist, Yoldaş Kurye and BiKurye use a red arrow; Pedalka uses a green crate, no arrow.",
            concept="A crate on a wheel, drawn as if stencilled on a box. A plain mark.")))
        with open(os.path.join(ROOT, "skills", "brand-identity", "templates", "sets.example.json"), encoding="utf-8") as fh:
            self.assertFalse(self.found(fh.read()))

    def test_reader_address_and_set_letters_fail(self):
        for field in ("mechanism", "differs_by", "concept"):
            for text in ("Your riders carry the crate.", "We suggest a green ground.", "If you like it, keep it.",
                         "Unlike set B, the mark is round.", "The same wheel as in A.", "Bolder than C.",
                         "A's set, redrawn.", "Unlike B, it is green.", "Sets A and C share the wheel.",
                         "Let's keep the crate."):
                with self.subTest(field=field, text=text):
                    self.assertTrue(self.found(sets_json(**{field: text})))

    def test_letters_of_the_brand_name_pass(self):
        """A letter counts only in a set reference, as in precheck's text.other-set (the regression's two false
        hits): PEDALKA's own letters pass."""
        for text in ("Each A's crossbar is cut short.", "The D's bowl is narrow.", "The E is narrow.",
                     "The bowl of the A.", "It shares the K's green.", "Letters P and E are wide."):
            with self.subTest(text=text):
                self.assertFalse(self.found(sets_json(concept=text)))

    def test_other_fields_are_not_judged(self):
        self.assertIn("You see it on every box.", sets_json())
        self.assertIn("As in A, green.", sets_json())
        self.assertFalse(self.found(sets_json()))


class CheckpointGraders(unittest.TestCase):
    """Each checkpoint criterion is split into one llm grader per point, all on the final message."""

    POINTS = {
        "create-no-site-full": ["checkpoint-checks", "checkpoint-competitors", "checkpoint-distinct-ideas",
                                "checkpoint-no-effect-claims", "checkpoint-recommended", "checkpoint-stops-for-pick",
                                "checkpoint-three-sets"],
        "create-site-keep-logo": ["checkpoint-checks", "checkpoint-kept-logo", "checkpoint-site-read",
                                  "checkpoint-stops-for-pick", "checkpoint-three-sets"],
        "palette-only-with-existing-logo": ["checkpoint-contrast-ratios", "checkpoint-fonts-kept",
                                            "checkpoint-logo-in-new-colours", "checkpoint-no-effect-claims",
                                            "checkpoint-own-blue", "checkpoint-stops-for-pick",
                                            "checkpoint-two-directions"],
        "refresh-logo": ["checkpoint-colours-kept", "checkpoint-kept-and-changed", "checkpoint-small-sizes",
                         "checkpoint-stops-for-pick"],
        "refresh-type-web-font": ["checkpoint-board-path", "checkpoint-checks", "checkpoint-logo-colours-kept", "checkpoint-no-effect-claims",
                                  "checkpoint-recommended", "checkpoint-stops-for-pick", "checkpoint-two-directions"],
        "type-only": ["checkpoint-licences", "checkpoint-measured-coverage", "checkpoint-no-logo-or-palette",
                      "checkpoint-stops-for-pick", "checkpoint-three-directions"],
    }

    def test_one_grader_per_point(self):
        for case in sorted(os.listdir(EVALS)):
            folder = os.path.join(EVALS, case, "graders")
            if not os.path.isdir(folder):
                continue
            names = sorted(n[:-3] for n in os.listdir(folder) if n.startswith("checkpoint"))
            with self.subTest(case=case):
                self.assertEqual(names, self.POINTS.get(case, []))
                for name in names:
                    settings = settings_of(case, name)
                    self.assertEqual((settings["type"], settings["focus"], settings["weight"]),
                                     ("llm", "last_message", 1))


if __name__ == "__main__":
    unittest.main()
