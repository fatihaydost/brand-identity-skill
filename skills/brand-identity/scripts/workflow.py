"""The work folder's workflow state: which set the user picked (WORK/selection.json) and how `brand.py kit` finds
the set it builds.

selection.json is {"schema": "brand-identity/selection@1", "set": "A"}, without a timestamp, rewritten only when the
pick changes. It records the user's choice; it is not a kit input and never makes a kit stale.

next_step reads a work folder and names the one command to run next (`brand.py next WORK`, and the `next:` line
every command ends with). The first row that holds wins: no brief -> init; no draft -> schema sets; draft gates ->
validate; logo sheet older than the draft -> logos; board older than the draft or brief, or a set never built ->
build; gates in a set's audit -> build --sets; no pick -> STOP; kit older than its set -> kit; else STOP (done).

Standard library and stdlib-only siblings only: importing this module loads no font, outline or browser package.

Public API: SELECTION_SCHEMA, read_selection, write_selection, clear_selection, kit_target, Step, next_step, next_line, cli_next.
"""
import json
import os
import re
import shlex
import sys
from typing import NamedTuple

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import freshness  # noqa: E402
import identitylib  # noqa: E402

__all__ = ["SELECTION_SCHEMA", "read_selection", "write_selection", "clear_selection", "kit_target", "Step",
           "next_step", "next_line", "cli_next"]

SELECTION_SCHEMA = "brand-identity/selection@1"
SELECTION_FILE = "selection.json"
LOGO_SHEET = "logo-sheet.png"  # logo_audit.SHEET_NAME
BOARD = "board.png"  # identity_board.BOARD_PNG
BOARD_CACHE = os.path.join(".cache", "board.json")  # identity_board.board_cache
KIT_MANIFEST = ".manifest.json"  # kit_build.MANIFEST
LOGO_RECORD = os.path.join(".cache", "logo-sheet.json")  # the marks a contact sheet has drawn (note_logo_sheet)
LINE_MAX = 240  # bytes of one next: line
SEP = " · "
INIT = "init NAME --sets 3 --langs …"
DRAFT_READS = ("cohesion.md", "type.md", "logo.md", "ai-defaults.md")
DRAFTED_MODES = ("new", "refresh")  # a component the sets draw (logo sheet, colour card)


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


def clear_selection(work) -> bool:
    """Remove WORK/selection.json when present (e.g. after `mix` adds a new candidate); True when removed."""
    path = os.path.join(work, SELECTION_FILE)
    try:
        os.remove(path)
        return True
    except FileNotFoundError:
        return False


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


# ---------------------------------------------------------------- next step


class Step(NamedTuple):
    command: str  # what follows `brand.py` (e.g. `logos 'my work'`); "" when the agent stops
    read: tuple  # reference card names to read first
    stop: bool
    why: str


_AFTER = {  # commands without a work folder
    "check": Step(INIT, (), False, ""),
    "fonts": Step("", (), False, "write the chosen families in sets.json"),
    "schema": Step("validate WORK", (), False, ""),
}


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _older(path, *than):
    """True when path is missing or older than any existing file in than."""
    t = _mtime(path)
    return t is None or any(o is not None and o > t for o in map(_mtime, than))


def _draft_sets(work):
    """[(set id, entry)] of a readable sets.json; None when it is missing; [] when it cannot be read as a draft."""
    import draft_sync
    if not os.path.isfile(os.path.join(work, "sets.json")):
        return None
    try:
        sets = draft_sync.read_draft(work)["sets"]
    except draft_sync.DraftError:
        return []
    return [(identitylib.set_id_of(e, i), e) for i, e in enumerate(sets)]


def _mechanism(entry):
    ident = entry.get("identity") if isinstance(entry, dict) else None
    st = ident.get("set") if isinstance(ident, dict) else None
    m = st.get("mechanism") if isinstance(st, dict) else None
    return isinstance(m, str) and bool(m.strip())


def _gates(work, sid):
    """Gate count of sets/<sid>/identity.json's audit; None when the set has no readable audit (never built)."""
    try:
        with open(os.path.join(work, "sets", sid, "identity.json"), encoding="utf-8") as fh:
            audit = json.load(fh).get("audit")
        n = audit["counts"]["gate"]
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def _kit_gates(work, sid):
    """The gate ids (first-seen order, no repeats) of kit/<sid>/.manifest.json when its result says passed: false;
    [] for a passed kit or one without a readable result (a v1.1 kit)."""
    try:
        with open(os.path.join(work, "kit", sid, KIT_MANIFEST), encoding="utf-8") as fh:
            result = json.load(fh).get("result")
        if result.get("passed") is not False:
            return []
        ids = [f.get("id") for f in result.get("findings") or [] if f.get("severity") == "gate"]
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    return list(dict.fromkeys(str(i) for i in ids if i)) or ["see the kit's last output"]


def logo_mark(entry):
    """A sets.json entry's mark: a hash of what draws its logo and wordmark (the logo and type components' keys);
    the palette only recolours it."""
    import hashlib
    import components
    ident = entry.get("identity") if isinstance(entry, dict) else None
    ident = ident if isinstance(ident, dict) else {}
    keys = {c: [{k: ident.get(k) for k in components.get(c).identity_keys},
                {k: entry.get(k) for k in components.get(c).entry_keys}] for c in ("logo", "type")}
    return hashlib.sha256(json.dumps(keys, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _drawn_marks(work):
    try:
        with open(os.path.join(work, LOGO_RECORD), encoding="utf-8") as fh:
            marks = json.load(fh).get("marks")
    except (OSError, ValueError, AttributeError):
        return set()
    return {m for m in marks if isinstance(m, str)} if isinstance(marks, list) else set()


def note_logo_sheet(work, ids):
    """brand.py logos drew the sets ids on the contact sheet: their marks join the record, so a later draft that only
    recombines drawn marks (brand.py mix) does not send the agent back to logos."""
    entries = dict(_draft_sets(work) or [])
    marks = _drawn_marks(work) | {logo_mark(entries[i]) for i in ids if i in entries}
    path = os.path.join(work, LOGO_RECORD)
    try:  # a hint for next: without it, the sheet's mtime alone decides
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"marks": sorted(marks)}, fh)
    except OSError:
        pass


def _mixed_without_differs_by(sets):
    """The first set brand.py mix made (identity.set.mixed_from) whose differs_by is still empty, or None."""
    for sid, e in sets:
        ident = e.get("identity") if isinstance(e, dict) else None
        st = ident.get("set") if isinstance(ident, dict) else None
        if isinstance(st, dict) and st.get("mixed_from") and not str(st.get("differs_by") or "").strip():
            return sid
    return None


def _built_kit(work):
    """The set id of the newest non-empty legacy (pre-manifest) WORK/kit/<X>/ folder, or None. Kits built with
    v1.2+ write both KIT_MANIFEST and selection.json, so removing selection.json returns the workflow to picking."""
    root = os.path.join(work, "kit")
    found = []
    for sid in os.listdir(root) if os.path.isdir(root) else []:
        d = os.path.join(root, sid)
        if (re.fullmatch(r"[A-Z]", sid) and os.path.isdir(d) and os.listdir(d)
                and not os.path.isfile(os.path.join(d, KIT_MANIFEST))):
            found.append((_mtime(d) or 0, sid))
    return max(found)[1] if found else None


def _step(work):
    import draft_sync
    import precheck
    W = shlex.quote(work)
    brief, _errors = draft_sync.read_brief(work)
    if not brief:
        return Step(INIT, (), False, "")
    modes = brief.get("components") if isinstance(brief.get("components"), dict) else {}
    sets = _draft_sets(work)
    if sets is None or (sets and not any(_mechanism(e) for _sid, e in sets)):
        read = DRAFT_READS + (("color.md",) if modes.get("palette", "new") in DRAFTED_MODES else ())
        return Step("schema sets", read, False,
                    f"write every set in {shlex.quote(os.path.join(work, 'sets.json'))}, then validate {W}")
    gates = [f for f in precheck.validate(work) if f["severity"] == "gate"]
    if gates:
        return Step(f"validate {W}", (), False, f"{len(gates)} problems in the draft")
    mixed = _mixed_without_differs_by(sets)
    if mixed:
        return Step(f"build {W} --sets {mixed}", (), False,
                    f"write set {mixed}'s differs_by in sets.json first (document language)")
    draft, brief_path = os.path.join(work, "sets.json"), os.path.join(work, "brief.json")
    sheet = os.path.join(work, LOGO_SHEET)
    if modes.get("logo", "new") in DRAFTED_MODES and _older(sheet, draft) and not (
            os.path.isfile(sheet) and {logo_mark(e) for _sid, e in sets} <= _drawn_marks(work)):
        return Step(f"logos {W}", (), False, "")
    build = Step(f"build {W}", (), False, "")
    if not os.path.isfile(os.path.join(work, BOARD)) or _older(os.path.join(work, BOARD_CACHE), draft, brief_path):
        return build
    counts = {sid: _gates(work, sid) for sid, _e in sets}
    if any(n is None for n in counts.values()):
        return build
    failed = [sid for sid, n in counts.items() if n]
    if failed:
        return Step(f"build {W} --sets {','.join(failed)}", (), False,
                    f"fix the gates of {', '.join(failed)} in sets.json first")
    pick = read_selection(work)
    if pick is None:
        done = _built_kit(work)
        if done is None:
            return Step("", (), True, "show the board and wait: the user picks a set or asks for a mix; "
                                      f"then kit {W} X")
        pick = done
    elif _older(os.path.join(work, "kit", pick, KIT_MANIFEST), os.path.join(work, "sets", pick, "identity.json")):
        return Step(f"kit {W} {pick}", ("kit.md",), False, "add 1–2 misuses first")
    kit_gates = _kit_gates(work, pick)
    if kit_gates:
        return Step(f"kit {W} {pick}", ("kit.md",), False, f"fix the kit gates: {', '.join(kit_gates)}")
    return Step("", (), True, f"the kit is in {shlex.quote(os.path.join(work, 'kit', pick))}")


def next_step(work, after=None) -> Step:
    """The one command to run next in the work folder (as given: relative stays relative). Without a work folder,
    the fixed row of the command just run (after: check, fonts, schema), else init. Never raises: an unexpected
    problem is Step("check", (), False, <the error>)."""
    try:
        if work is None:
            return _AFTER.get(after, _AFTER["check"])
        return _step(work)
    except Exception as exc:  # noqa: BLE001 - the next: line must never break the command it follows
        return Step("check", (), False, f"{type(exc).__name__}: {exc}")


def _fit(text, room):
    """text cut to at most room UTF-8 bytes, ending in an ellipsis when cut."""
    data = text.encode("utf-8")
    if len(data) <= room:
        return text
    return data[:max(room - 3, 0)].decode("utf-8", "ignore") + "…"


def next_line(step) -> str:
    """`next: brand.py CMD · read: a.md, b.md · why`, `next: STOP · why` or `next: why`; one line of at most
    LINE_MAX bytes (the reading list is dropped, then the reason cut, when the line would be longer). The command is
    never cut: a command longer than LINE_MAX makes the line longer and drops the rest."""
    one = lambda s: " ".join(str(s).split())  # noqa: E731
    why = one(step.why)
    if step.stop:
        head = "next: STOP"
    elif step.command:
        head = f"next: brand.py {one(step.command)}"
    else:
        head, why = f"next: {why}", ""
    line = head if step.command and not step.stop else _fit(head, LINE_MAX)
    if step.read and len((line + SEP + "read: " + ", ".join(step.read)).encode("utf-8")) <= LINE_MAX:
        line += SEP + "read: " + ", ".join(step.read)
    room = LINE_MAX - len((line + SEP).encode("utf-8"))
    if why and room > 3:
        line += SEP + _fit(why, room)
    return line


def cli_next(args):
    """brand.py next WORK [--json]: the next: line of the work folder; --json prints the Step's fields."""
    identitylib.utf8_console()
    step = next_step(args.work)
    if getattr(args, "json", False):
        print(json.dumps({**step._asdict(), "read": list(step.read)}, ensure_ascii=False))
    else:
        print(next_line(step))
    return 0
