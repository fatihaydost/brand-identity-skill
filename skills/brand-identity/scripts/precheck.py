"""`brand.py validate WORK`: every draft, brief, palette and font-name problem of a work folder in one run.

No browser, no font download, no fontTools: the draft is synced in memory (draft_sync.sync(write=False), which
writes nothing), each prefixed error becomes one finding, each set's draft palette is checked with
colorlib.validate_palette, and the display and text faces of a new or refreshed type are looked up in the font
catalogue (a face that names a file, or a Fontshare, commercial or user face, needs that file). Contrast, glyph
coverage, licences and renders stay in `build`. Each set's text is read alone on its own card (spec 7.10a.3):
set_text_findings warns when it names another set or addresses the reader.

`brand.py schema [sets|identity|brief]`: a short field guide (templates/schema-guide.json) for the model writing
those files: one line per field, then a minimal example.

Public API: validate, cli_validate, set_text_findings, set_identities, TEXT_FIELDS, schema_text, cli_schema.
"""
import copy
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import colorlib  # noqa: E402
import draft_sync  # noqa: E402
import identitylib  # noqa: E402

__all__ = ["validate", "cli_validate", "set_text_findings", "set_identities", "TEXT_FIELDS", "schema_text",
           "cli_schema"]

FACES = ("display", "text")  # the roles every set draws with; mono is optional
CHECKED_TYPE_MODES = ("new", "refresh")  # a kept or absent type is the user's: not looked up in the catalogue
FILE_SOURCES = ("fontshare", "commercial", "user")  # never downloaded: build needs the face's file
NO_PALETTE = "no palette in sets.json"  # draft_sync's note when colours fall back to placeholders
_RANK = {"gate": 0, "warn": 1, "info": 2}
TEXT_FIELDS = ("set.mechanism", "set.differs_by", "logo.concept")  # the set's own text, read alone on its card
MIN_NAME = 3  # a shorter set name is not looked for (it hides inside ordinary words)
LINT_KEY = "lint.second_person"  # i18n catalogue list: words (whole) and *suffixes that address the reader
_I18N_DIR = os.path.join(os.path.dirname(HERE), "assets", "i18n")
SCHEMA_GUIDE = os.path.join(os.path.dirname(HERE), "templates", "schema-guide.json")
SCHEMA_KINDS = ("sets", "identity", "brief")
_APOSTROPHES = "'\u2019"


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


def _field(ident, path):
    head, _, key = path.partition(".")
    part = ident.get(head) if isinstance(ident, dict) else None
    value = part.get(key) if isinstance(part, dict) else None
    return value if isinstance(value, str) else ""


def _set_of(ident):
    st = ident.get("set") if isinstance(ident, dict) else None
    return st if isinstance(st, dict) else {}


def _alnum(text, i):
    return 0 <= i < len(text) and text[i].isalnum()


_LETTER_BEFORE = re.compile(r"(?:\bsets?|\bas in|\bunlike|\bthan|\bvs\.?|\bversus)\s+$", re.I)
_LETTER_AFTER = re.compile(r"['\u2019]s\s+set\b|\s+seti", re.I)  # "A's set", Turkish "A seti", "A setindeki"


def _names_letter(text, letter):
    """Whether a capital set letter stands alone in text (no letter or digit on either side) in a set reference:
    after "set", "as in", "unlike", "than", "vs" ("unlike B"), before "'s set" or Turkish "seti" ("A's set",
    "A setindeki"), or with a Turkish suffix after an apostrophe (A'daki, B\u2019nin). A letter of the brand name
    ("each A's crossbar", "the E") is not a set."""
    for m in re.finditer(re.escape(letter), text):
        i, j = m.start(), m.end()
        if _alnum(text, i - 1) or _alnum(text, j):
            continue
        if _LETTER_BEFORE.search(text[:i]) or _LETTER_AFTER.match(text, j):
            return True
        if j + 1 < len(text) and text[j] in _APOSTROPHES and text[j + 1].isalpha() and \
                not re.match(r"s\b", text[j + 1:]):
            return True
    return False


def _names_set(text, name):
    """Whether a set's name stands in text as a whole word (casefolded): "Close" is not in "closed"."""
    return re.search(r"(?<![^\W_])" + re.escape(name.casefold()) + r"(?![^\W_])", text.casefold()) is not None


def _second_person_lists():
    """{language: list} of the shipped catalogues that carry a lint.second_person list (read here: i18nlib keeps
    only string values)."""
    out = {}
    for fn in sorted(os.listdir(_I18N_DIR)) if os.path.isdir(_I18N_DIR) else []:
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(_I18N_DIR, fn), encoding="utf-8") as fh:
                words = json.load(fh).get(LINT_KEY)
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(words, list) and all(isinstance(w, str) for w in words):
            out[fn[:-5]] = words
    return out


def _second_person_pattern(words):
    """One regex for a lint list (matched on casefolded text): a plain word whole, a *suffix at a word's end."""
    alts = []
    for w in words:
        w = w.casefold().replace("\u2019", "'")
        if w.startswith("*") and len(w) > 1:
            alts.append(r"[^\W\d_]+" + re.escape(w[1:]))
        elif w:
            alts.append(re.escape(w))
    return re.compile(r"(?<![^\W_])(?:" + "|".join(alts) + r")(?![^\W_])") if alts else None


def set_text_findings(identities, second_person=None):
    """Warns on each set's text (TEXT_FIELDS), which the user reads alone on that set's card: `text.other-set` when
    it names another set (its name, 3+ characters, as a whole word; its letter in a set reference, see _names_letter)
    and `text.second-person` when it addresses the reader, by the word list of the brand's document language
    (second_person: {language: words}; default: the shipped catalogues' lint.second_person; a language without a
    list is not checked). identities: {set id: identity dict}. Findings carry `set`; never raises on a partial
    identity."""
    import i18nlib  # stdlib-only
    lists = _second_person_lists() if second_person is None else second_person
    patterns = {}
    names = {sid: str(_set_of(ident).get("name") or "").strip() for sid, ident in identities.items()}
    out = []
    for sid, ident in identities.items():
        texts = {path: _field(ident, path) for path in TEXT_FIELDS}
        own = names[sid].casefold()
        hits = {}
        for other, name in names.items():
            if other == sid:
                continue
            for path, text in texts.items():
                if len(name) >= MIN_NAME and name.casefold() != own and _names_set(text, name):
                    hits.setdefault(path, []).append(f'"{name}"')
                elif isinstance(other, str) and len(other) == 1 and _names_letter(text, other):
                    hits.setdefault(path, []).append(other)
        if hits:
            where = "; ".join(f"{path} names {', '.join(v)}" for path, v in hits.items())
            out.append(_finding("text.other-set", "cohesion", "warn",
                                f"set {sid}: {where}; each set's text is read alone on its card: describe this set "
                                f"without naming another", sid))
        brand = ident.get("brand") if isinstance(ident, dict) else None
        lang = i18nlib.doc_lang(brand if isinstance(brand, dict) else {})
        if lang not in patterns:
            words = lists.get(lang)
            patterns[lang] = _second_person_pattern(words) if isinstance(words, list) else None
        pat = patterns[lang]
        if pat is None:
            continue
        found = {}
        for path, text in texts.items():
            for m in pat.finditer(text.casefold().replace("\u2019", "'")):
                found.setdefault(path, []).append(m.group(0))
        if found:
            where = "; ".join(f"{path}: {', '.join(dict.fromkeys(v))}" for path, v in found.items())
            out.append(_finding("text.second-person", "cohesion", "warn",
                                f"set {sid} addresses the reader ({where}); describe the brand, not the person "
                                f"reading", sid))
    return out


def set_identities(work):
    """{set id: identity dict} of the built set folders WORK/sets/<A-Z>/identity.json; a folder whose identity
    cannot be read is left out."""
    out = {}
    root = os.path.join(work, "sets")
    for sid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not re.fullmatch(r"[A-Z]", sid):
            continue
        try:
            with open(os.path.join(root, sid, "identity.json"), encoding="utf-8") as fh:
                ident = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(ident, dict):
            out[sid] = ident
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
    for f in set_text_findings({rec["id"]: rec["identity"] or {} for rec in records}):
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


def _guide(kind):
    if kind not in SCHEMA_KINDS:
        raise ValueError(f"unknown schema kind {kind!r}; use one of {', '.join(SCHEMA_KINDS)}")
    with open(SCHEMA_GUIDE, encoding="utf-8") as fh:
        return json.load(fh)[kind]


def _indented(value, pad="", width=100):
    """Indented JSON in which an object or list whose one-line form fits in width stays on one line."""
    flat = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or len(pad) + len(flat) <= width:
        return flat
    inner = pad + " "
    if isinstance(value, dict):
        items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {_indented(v, inner, width)}" for k, v in value.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    return "[\n" + ",\n".join(inner + _indented(v, inner, width) for v in value) + "\n" + pad + "]"


def schema_text(kind="sets"):
    """The field guide of sets.json, identity.json or brief.json: its about line, one line per field
    (`path  type  required|optional  note`), then `minimal:` and a minimal example as indented JSON."""
    g = _guide(kind)
    lines = [g["about"]]
    lines += ["  ".join(x for x in field if x) for field in g["fields"]]
    lines += ["minimal:", _indented(g["minimal"])]
    return "\n".join(lines) + "\n"


def cli_schema(args):
    """brand.py schema [sets|identity|brief] [--json]: the field guide; --json prints the kind's guide object."""
    identitylib.utf8_console()
    if args.json:
        print(json.dumps(_guide(args.kind), ensure_ascii=False))
    else:
        sys.stdout.write(schema_text(args.kind))
    return 0
