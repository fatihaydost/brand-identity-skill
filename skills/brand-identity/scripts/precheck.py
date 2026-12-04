"""`brand.py validate WORK`: every draft, brief, palette and font-name problem of a work folder in one run.

No browser, no font download, no fontTools: the draft is synced in memory (draft_sync.sync(write=False), which
writes nothing), each prefixed error becomes one finding, each set's draft palette is checked with
colorlib.validate_palette, and the display and text faces of a new or refreshed type are looked up in the font
catalogue (a face that names a file, or a Fontshare, commercial or user face, needs that file). Contrast, glyph
coverage, licences and renders stay in `build`.

Public API: validate, cli_validate.
"""
import copy
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import colorlib  # noqa: E402
import draft_sync  # noqa: E402
import identitylib  # noqa: E402

__all__ = ["validate", "cli_validate"]

FACES = ("display", "text")  # the roles every set draws with; mono is optional
CHECKED_TYPE_MODES = ("new", "refresh")  # a kept or absent type is the user's: not looked up in the catalogue
FILE_SOURCES = ("fontshare", "commercial", "user")  # never downloaded: build needs the face's file
NO_PALETTE = "no palette in sets.json"  # draft_sync's note when colours fall back to placeholders
_RANK = {"gate": 0, "warn": 1, "info": 2}


def _finding(id, component, severity, message, set_id):
    f = identitylib.finding(id, component, severity, message)
    f["set"] = set_id
    return f


def _mode(rec, component):
    comps = (rec["identity"] or {}).get("components")
    entry = comps.get(component) if isinstance(comps, dict) else None
    return (entry.get("mode") or "new", entry.get("source")) if isinstance(entry, dict) else ("new", None)


def _palette_needed(rec):
    """Build gates a missing palette (palette.missing) for a new palette and a refresh without a source."""
    mode, source = _mode(rec, "palette")
    return mode == "new" or (mode == "refresh" and not source)


def _record_findings(rec):
    """The record's prefixed sync errors as findings; brief and sets.json-wide errors have set None."""
    sid, out = rec["id"], []
    for err in rec.get("errors") or []:
        prefix, _, rest = err.partition(": ")
        if prefix == "identity":
            out.append(_finding("identity.contract", "cohesion", "gate", rest, sid))
        elif prefix == "brief":
            out.append(_finding("brief.contract", "cohesion", "gate", rest, None))
        elif prefix == "sets":
            own = rest.startswith("sets[")  # an entry's own shape; the rest (e.g. the schema) is the file's
            out.append(_finding("sets.contract", "cohesion", "gate", rest, sid if own else None))
        elif prefix == "palette":
            sev = "warn" if rest.startswith(NO_PALETTE) and not _palette_needed(rec) else "gate"
            out.append(_finding("palette.contract", "palette", sev, rest, sid))
        else:  # a component's sync hook, or a draft key it rejected (misuse_svgs.<name>)
            out.append(_finding("sets.contract", "cohesion", "gate", err, sid))
    return out


def _palette_findings(entry, sid):
    """One gate for the first contract problem of the set's draft palette (partial or built), else []."""
    pal = entry.get("palette") if isinstance(entry, dict) else None
    if not isinstance(pal, dict):
        return []  # absent: draft_sync notes it; not an object: sets.json's shape check reports it
    try:
        pal = identitylib.upcast("palette", copy.deepcopy(pal))
    except identitylib.IdentityError:
        return []  # draft_sync reports it as a sets.json error
    try:
        colorlib.validate_palette(pal, partial=True, source="palette")
    except colorlib.PaletteError as e:
        msg = str(e)
        return [_finding("palette.contract", "palette", "gate", msg[len("palette: "):] if msg.startswith("palette: ")
                         else msg, sid)]
    return []


def _file_finding(role, file, set_dir, sid):
    """Build opens a relative file from the current folder (typelib), logos and cards from the set folder."""
    p = os.path.expanduser(file)
    if os.path.isabs(p):
        found = [os.path.isfile(p)]
    else:
        found = [os.path.isfile(os.path.join(base, p)) for base in (os.getcwd(), set_dir)]
    if not any(found):
        return [_finding("type.file-missing", "type", "gate", f'type.{role}.file "{file}" not found', sid)]
    if not all(found):
        where = "the current folder" if found[0] else "the set folder"
        return [_finding("type.file-relative", "type", "warn",
                         f'type.{role}.file "{file}" is found only from {where}; give an absolute path', sid)]
    return []


def _type_findings(rec):
    """Can each display/text face of a new or refreshed type be found: its file, else (a Google family) the
    catalogue. A fontshare, commercial or user face needs its file, as typelib.resolve_font says."""
    ty = (rec["identity"] or {}).get("type")
    if _mode(rec, "type")[0] not in CHECKED_TYPE_MODES or not isinstance(ty, dict):
        return []
    import typelib  # stdlib-only, but its catalogue is only needed here
    out = []
    for role in FACES:
        face = ty.get(role)
        if not isinstance(face, dict):
            continue
        fam, file = face.get("family"), face.get("file")
        src = str(face.get("source") or "google").lower()
        if isinstance(file, str) and file.strip():
            out += _file_finding(role, file, rec["set_dir"], rec["id"])
        elif src in FILE_SOURCES:
            out.append(_finding("type.file-missing", "type", "gate",
                                f'type.{role}.file: a {src} face ("{fam}") needs the file of the licensed copy',
                                rec["id"]))
        elif isinstance(fam, str) and fam.strip() and typelib.catalog_entry(fam) is None:
            out.append(_finding("type.family-unknown", "type", "gate",
                                f'type.{role}.family "{fam}" is not in the catalogue (fonts search finds families)',
                                rec["id"]))
    return out


def _check(work):
    """(problems, number of sets); a sets.json that cannot be read is the single draft.file gate."""
    try:
        records = draft_sync.sync(work, write=False)
        entries = {}
        for i, e in enumerate(draft_sync.read_draft(work)["sets"]):
            entries.setdefault(identitylib.set_id_of(e, i), e)  # a repeated id has no record: the first wins
    except draft_sync.DraftError as e:
        return [_finding("draft.file", "cohesion", "gate", str(e), None)], 0
    problems, seen = [], set()

    def add(f):
        key = (f["set"], f["id"], f["severity"], f["message"])
        if key not in seen:  # brief and file-wide errors repeat on every record
            seen.add(key)
            problems.append(f)

    for rec in records:
        own_palette = _palette_findings(entries.get(rec["id"]), rec["id"])
        for f in own_palette:
            add(f)
        for f in _record_findings(rec):
            if own_palette and f["id"] == "palette.contract":
                continue  # the in-memory build failed on the same palette error
            add(f)
        for f in _type_findings(rec):
            add(f)
    problems.sort(key=lambda f: (_RANK[f["severity"]], f["set"] is None, f["set"] or ""))
    return problems, len(records)


def validate(work):
    """Every problem of the work folder's draft, brief, palettes and font names as findings
    (identitylib.finding plus `set`: the set id or None); [] when the draft is ready to build. Never raises for a
    broken folder: a sets.json that cannot be read is one `draft.file` gate. Writes nothing."""
    return _check(work)[0]


def cli_validate(args):
    """brand.py validate WORK [--json]: one line per problem, gates first, then the summary line.
    Exit 0 without gates, 1 with gates, 2 when sets.json is missing or cannot be read."""
    identitylib.utf8_console()
    problems, n = _check(args.work)
    counts = {s: sum(1 for p in problems if p["severity"] == s) for s in ("gate", "warn")}
    if any(p["id"] == "draft.file" for p in problems):
        if args.json:
            print(json.dumps({"ok": False, "counts": counts, "problems": problems}, ensure_ascii=False))
        print(f"error: {problems[0]['message']}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"ok": not counts["gate"], "counts": counts, "problems": problems}, ensure_ascii=False))
    else:
        for p in problems:
            print(f"{p['set'] or '-'} {p['severity']} {p['id']}: {p['message']}")
        print(f"validate: {counts['gate']} gate, {counts['warn']} warn" if problems else f"validate: ok ({n} sets)")
    return 1 if counts["gate"] else 0
