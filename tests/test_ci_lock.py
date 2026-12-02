"""requirements-ci.lock: the hashed lock CI installs from stays consistent with the requirements*.txt ranges."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, "requirements-ci.lock")
REQUIREMENTS = [os.path.join(ROOT, name) for name in ("requirements.txt", "requirements-dev.txt")]


def normalize(name):
    """PEP 503 name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


def version_tuple(version):
    """Leading numeric release parts, e.g. '4.60.1' -> (4, 60, 1)."""
    return tuple(int(part) for part in re.match(r"\d+(?:\.\d+)*", version).group().split("."))


def requirement_floors():
    """{normalized name: '>=' floor or None} from requirements*.txt, without -r lines and comments."""
    floors = {}
    for path in REQUIREMENTS:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if not line or line.startswith("-r"):
                    continue
                name = re.match(r"[A-Za-z0-9._-]+", line).group()
                floor = re.search(r">=\s*([0-9][0-9A-Za-z.]*)", line)
                floors[normalize(name)] = floor.group(1) if floor else None
    return floors


def lock_lines():
    with open(LOCK, encoding="utf-8") as fh:
        return fh.read().splitlines()


def lock_pins():
    """[(normalized name, version)] for every '==' line of the lock, marker lines included."""
    pins = []
    for line in lock_lines():
        match = re.match(r"([A-Za-z0-9._-]+)==([^\s;\\]+)", line)
        if match:
            pins.append((normalize(match.group(1)), match.group(2)))
    return pins


class CiLock(unittest.TestCase):
    def test_every_requirement_is_pinned(self):
        pinned = {name for name, _ in lock_pins()}
        for name in requirement_floors():
            with self.subTest(name=name):
                self.assertIn(name, pinned)

    def test_pins_meet_the_floors(self):
        pins = lock_pins()
        for name, floor in requirement_floors().items():
            if floor is None:
                continue
            for pinned_name, version in pins:
                if pinned_name == name:
                    with self.subTest(name=name, version=version):
                        self.assertGreaterEqual(version_tuple(version), version_tuple(floor))

    def test_lock_has_hashes(self):
        lines = lock_lines()
        checked = 0
        for i, line in enumerate(lines):
            if re.match(r"[A-Za-z0-9._-]+==", line):
                checked += 1
                following = lines[i + 1].strip() if i + 1 < len(lines) else ""
                with self.subTest(pin=line.split()[0]):
                    self.assertTrue(following.startswith("--hash=sha256:"), following)
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
