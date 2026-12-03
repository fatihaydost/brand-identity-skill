"""Test helpers for the component and target registries: register a fake component (and its i18n labels) or a
fake target for one block.

    with fake_components.registered(fake_components.SWATCHBOOK):
        ...   # "swatchbook" is a set-stage component; its labels resolve in English
    with fake_components.registered_targets(spec):
        ...   # a TargetSpec of scripts/targets.py, for the kit
"""
import atexit
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "brand-identity", "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bench_build  # noqa: E402
import brand  # noqa: E402
import components  # noqa: E402
import i18nlib  # noqa: E402
import identitylib  # noqa: E402
import kit_build  # noqa: E402
import presentlib  # noqa: E402
import targets  # noqa: E402

SWATCHBOOK = components.ComponentSpec(name="swatchbook", identity_keys=("swatchbook",))
# labels a fake component brings when registered() is given none
LABELS = {"swatchbook": {"comp.swatchbook": "Swatchbook", "board.col.swatchbook": "Swatchbook",
                         "check.swatchbook": "Swatchbook"}}


_real_find_spec = importlib.util.find_spec
_real_typelib = presentlib._typelib


_session_cache = []  # the XDG_CACHE_HOME (or None) offline() replaced, until restore() puts it back
_own_caches = []     # the empty font caches offline() made


def offline():
    """Fixture fonts only: no typelib downloads, the kit's logo step as if logolib were absent, and an empty font
    cache of its own. presentlib's offline fallback looks for a family in the font cache before the fixtures, and
    the session's cache changes while other tests (other xdist workers, child processes with the real typelib)
    download fonts into it: a font that appears between two builds would change the faces and every hash."""
    presentlib._typelib = lambda: None

    def find_spec(name, *a, **k):
        return None if name == "logolib" else _real_find_spec(name, *a, **k)
    kit_build.importlib.util.find_spec = find_spec
    if not _session_cache:
        _session_cache.append(os.environ.get("XDG_CACHE_HOME"))
    cache = tempfile.mkdtemp(prefix="bi-offline-cache-")
    _own_caches.append(cache)
    os.environ["XDG_CACHE_HOME"] = cache


def restore():
    """Undo offline(): typelib, the logo step and the session's font cache are back; the empty caches are removed."""
    kit_build.importlib.util.find_spec = _real_find_spec
    presentlib._typelib = _real_typelib
    if _session_cache:
        previous = _session_cache.pop()
        if previous is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = previous
    while _own_caches:
        shutil.rmtree(_own_caches.pop(), ignore_errors=True)


atexit.register(restore)  # classes that go offline in setUpClass never restore: leave no temp folder behind


def page(name):
    """A kit page builder for a fake component's kit_pages hook."""
    return lambda k: {"name": name, "section": name, "subs": [name], "content": f"<div>{name}</div>"}


@contextlib.contextmanager
def registered(*specs, labels=None):
    """Register specs and add labels ({i18n key: text}) to the English catalogue; undo both on exit. Without
    labels, each spec's entry in LABELS is used."""
    if labels is None:
        labels = {k: v for s in specs for k, v in LABELS.get(s.name, {}).items()}
    en = i18nlib.catalogue("en")
    added_labels = [k for k in labels if k not in en]
    done = []
    try:
        for spec in specs:
            components.register(spec)
            done.append(spec.name)
        for k in added_labels:
            en[k] = labels[k]
        yield
    finally:
        for k in added_labels:
            en.pop(k, None)
        for name in reversed(done):
            components.unregister(name)


@contextlib.contextmanager
def registered_targets(*specs):
    """Register target specs for one block; unregister them on exit."""
    done = []
    try:
        for spec in specs:
            targets.register(spec)
            done.append(spec.name)
        yield
    finally:
        for name in reversed(done):
            targets.unregister(name)


def init_work(tmp, sets=1):
    """A work folder under tmp: `brand.py init Ferrow` and the offline draft of `sets` sets (fixture fonts, no
    downloads). Returns its path."""
    with contextlib.redirect_stdout(io.StringIO()):
        rc = brand.main(["init", "Ferrow", "--sets", str(sets), "--langs", "en", "--root", tmp])
    if rc:
        raise RuntimeError(f"brand.py init exited {rc}")
    work = os.path.join(tmp, "ferrow")
    with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
        json.dump(bench_build.offline_draft(sets), fh)
    return work


def entry(work, sid):
    """The sets.json entry of set `sid` in work."""
    with open(os.path.join(work, "sets.json"), encoding="utf-8") as fh:
        draft = json.load(fh)
    return next(e for i, e in enumerate(draft["sets"]) if identitylib.set_id_of(e, i) == sid)
