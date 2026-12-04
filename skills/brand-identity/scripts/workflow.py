"""The work folder's workflow state: which set the user picked (WORK/selection.json) and how `brand.py kit` finds
the set it builds.

selection.json is {"schema": "brand-identity/selection@1", "set": "A"}, without a timestamp, rewritten only when the
pick changes. It records the user's choice; it is not a kit input and never makes a kit stale.

Standard library and stdlib-only siblings only: importing this module loads no font, outline or browser package.

Public API: SELECTION_SCHEMA, read_selection, write_selection, kit_target.
"""
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import freshness  # noqa: E402
import identitylib  # noqa: E402

__all__ = ["SELECTION_SCHEMA", "read_selection", "write_selection", "kit_target"]

SELECTION_SCHEMA = "brand-identity/selection@1"
SELECTION_FILE = "selection.json"


def _set_ids(work):
    return [os.path.basename(d) for d in identitylib.set_dirs(work)]


def read_selection(work):
    """The set id recorded in WORK/selection.json, or None when the file is missing or broken, or names a set
    that has no identity.json."""
    try:
        with open(os.path.join(work, SELECTION_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    sid = data.get("set") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and sid in _set_ids(work) else None


def write_selection(work, set_id) -> bool:
    """Record set_id as the user's pick in WORK/selection.json; True when the file was (re)written."""
    return freshness.write_if_changed(os.path.join(work, SELECTION_FILE),
                                      {"schema": SELECTION_SCHEMA, "set": set_id})


def kit_target(target, set_id):
    """(work, set id) for `brand.py kit TARGET [SET]`. TARGET with an identity.json is a set folder; otherwise it is
    the work folder and the set is set_id (upper-cased) or, without one, the recorded pick. ValueError with a
    message ready to print when no set is chosen, the set folder does not exist or the two disagree."""
    target = os.path.abspath(target)
    sid = set_id.strip().upper() if set_id else None
    if os.path.isfile(os.path.join(target, "identity.json")):
        folder = os.path.basename(target)
        if sid and sid != folder:
            raise ValueError(f"{target} is the folder of set {folder}, not {sid}; give the work folder and the set id")
        return identitylib.work_dir_of(target), folder
    sid = sid or read_selection(target)
    if not sid:
        raise ValueError("no set chosen: the user picks a set first; then: brand.py kit WORK X")
    ids = _set_ids(target)
    if sid not in ids:
        there = f"the sets are: {', '.join(ids)}" if ids else "it has no set with an identity.json"
        raise ValueError(f"no set {sid} in {target}; {there}")
    return target, sid
