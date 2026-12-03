"""The identity.json contract: load, validate, save, and walk a brand work folder.

identity.json (schema "brand-identity/identity@1") is the single source of truth for one identity set: the set's
idea, its axis position, the state of each component (logo, type, palette), the chosen typefaces, the logo build
instructions and a pointer to the set's palette.json. Every script that renders or audits a set reads it from here;
values are never hand-copied between files. See docs/architecture.md section 3.

Public API (names are a contract, docs/architecture.md section 11):
  load_identity, save_identity, validate_identity, identity_problems, Problem, set_dirs, work_dir_of, finding,
  IdentityError, brief_problems, sets_problems, set_id_of, upcast, UPCASTS, SCHEMAS, EVIDENCE, validate_type,
  validate_logo, validate_palette_ref, SCHEMA, COMPONENTS, MODES, STATUSES, AXES, LOGO_TYPES, PAIRING_MODES,
  FONT_SOURCES, default_aliases, default_reason. COMPONENTS and FINDING_COMPONENTS are read live from the component
  registry (components.py).
Standard library only.
"""
import copy
import json
import os
import re
from typing import NamedTuple

import colorlib
import components

__all__ = [
    "load_identity", "save_identity", "validate_identity", "identity_problems", "Problem", "set_dirs", "work_dir_of", "IdentityError",
    "finding", "SCHEMA", "AUDIT_SCHEMA", "BRIEF_SCHEMA", "SETS_SCHEMA", "SEVERITIES", "FINDING_COMPONENTS", "COMPONENTS", "MODES", "STATUSES", "AXES", "LOGO_TYPES", "PAIRING_MODES", "FONT_SOURCES",
    "MISUSE_GENERIC", "MISUSE_DEFAULT", "EVIDENCE", "SCHEMAS", "UPCASTS", "brief_problems", "sets_problems",
    "set_id_of", "upcast", "component_entry", "validate_type", "validate_logo", "validate_palette_ref",
    "default_aliases", "default_reason",
]

SCHEMA = "brand-identity/identity@1"
MODES = ("new", "refresh", "keep", "none")
STATUSES = ("proposed", "fixed", "not_applicable")
# Decision axes, scored -2..+2. The first pole is -2, the second +2 (references/cohesion.md).
AXES = {
    "warm_cool": ("warm", "cool"),
    "classic_contemporary": ("classic", "contemporary"),
    "playful_serious": ("playful", "serious"),
    "premium_accessible": ("premium", "accessible"),
    "quiet_loud": ("quiet", "loud"),
    "friend_authority": ("friend", "authority"),
}
LOGO_TYPES = ("wordmark", "symbol+wordmark", "symbol", "monogram")  # emblem is out of v1
PAIRING_MODES = ("single-family", "superfamily", "contrast", "same-designer", "data-face")
FONT_SOURCES = ("google", "fontshare", "commercial", "user")
CASES = ("as-is", "upper", "lower")
LOCKUPS = ("horizontal", "stacked")
EVIDENCE = colorlib.EVIDENCE  # one list for identity.json and palette.json rationale
CLEAR_SPACE_UNITS = ("cap-height", "symbol-half", "x-height")
# Kit misuse page (docs/architecture.md section 7.3): generic items the kit draws from the real logo. crowd = clear
# space broken by a neighbour; rearrange = symbol and wordmark swapped/rescaled (symbol+wordmark logos only).
MISUSE_GENERIC = ("stretch", "rotate", "recolour", "effects", "outline", "low-contrast", "crowd", "rearrange")
MISUSE_DEFAULT = ("stretch", "rotate", "recolour", "effects", "outline", "low-contrast")  # when logo.misuse is absent
_LANG_CODE = re.compile(r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})*$")

AUDIT_SCHEMA = "brand-identity/audit@1"
SEVERITIES = ("gate", "warn", "info")
BRIEF_SCHEMA = "brand-identity/brief@1"
SETS_SCHEMA = "brand-identity/sets@1"
SCHEMAS = {"identity": SCHEMA, "brief": BRIEF_SCHEMA, "sets": SETS_SCHEMA, "palette": "brand-identity/palette@1"}
# (kind, old schema) -> a step that returns the data in the next schema version. Empty in v1.2: the formats
# published in v1.0.0-v1.1.1 are the current ones.
UPCASTS = {}
SETS_MAX = 26
SET_SVG_FIELDS = ("symbol_svg", "symbol_small_svg", "wordmark_detail_svg", "app_icon_svg")

_SET_ID = re.compile(r"^[A-Z]$")


def __getattr__(name):
    """COMPONENTS and FINDING_COMPONENTS follow the component registry (a component registered later is in them)."""
    if name == "COMPONENTS":
        return components.names("set")
    if name == "FINDING_COMPONENTS":
        return components.finding_components()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class Problem(NamedTuple):
    """One contract violation: the dotted field path and what is wrong with it."""
    path: str
    message: str

    def __str__(self):
        return f"{self.path}: {self.message}"


class IdentityError(ValueError):
    """identity.json does not match the brand-identity/identity@1 contract. The message names the exact field;
    .problems lists every violation (empty when the error is not a contract check, e.g. a missing file)."""

    def __init__(self, message="", problems=None):
        super().__init__(message)
        self.problems = list(problems or [])


class _Collector:
    """Gathers problems in check order; need() returns whether the condition held, so a caller can skip the
    checks that depend on it."""

    def __init__(self):
        self.problems = []

    def need(self, cond, path, msg):
        if not cond:
            self.problems.append(Problem(path, msg))
        return bool(cond)


def _is_str(v):
    return isinstance(v, str) and v.strip() != ""


def _is_rooted(p):
    """True for a path that is absolute or rooted on any OS (Python 3.13 ntpath.isabs no longer counts "/x")."""
    return os.path.isabs(p) or p.startswith(("/", "\\")) or ":" in p


def _as_list(need, value, path):
    """A list-valued field: null counts as absent ([]); anything else that is not a list is one problem."""
    if value is None:
        return []
    return value if need(isinstance(value, list), path, "must be a list") else []


def _check_face(face, where, need):
    if not need(isinstance(face, dict), where, "must be an object"):
        return
    need(_is_str(face.get("family")), f"{where}.family", "required non-empty string")
    need(face.get("source") in FONT_SOURCES, f"{where}.source", f"must be one of {', '.join(FONT_SOURCES)}")
    need(_is_str(face.get("license")), f"{where}.license", "required (e.g. OFL-1.1, ITF-FFL-2.0, commercial)")
    weights = face.get("weights")
    need(isinstance(weights, list) and weights and all(isinstance(w, int) and 1 <= w <= 1000 for w in weights),
         f"{where}.weights", "non-empty list of integers 1..1000")
    loc = face.get("location", {})
    need(isinstance(loc, dict) and all(isinstance(v, (int, float)) for v in loc.values()), f"{where}.location",
         "object pinning every variable axis, e.g. {\"wght\": 600, \"opsz\": 144}; {} for static fonts")
    need(isinstance(face.get("features", []), list), f"{where}.features", "must be a list of OpenType tags")
    need(face.get("case", "as-is") in CASES, f"{where}.case", f"must be one of {', '.join(CASES)}")
    need(isinstance(face.get("tracking", 0), (int, float)), f"{where}.tracking", "number, 1/1000 em")


def _check_misuse(lg, need):
    items = lg["misuse"]
    if not need(isinstance(items, list) and 4 <= len(items) <= 6, "logo.misuse",
                "list of 4-6 items: {\"do\": \"stretch\"} (generic, drawn from the logo) or "
                "{\"svg\": \"logo/misuse-1.svg\", \"label\": \"...\"} (a misuse of this logo, drawn by you)"):
        return
    seen = set()
    for i, it in enumerate(items):
        where = f"logo.misuse[{i}]"
        if not need(isinstance(it, dict) and (("do" in it) != ("svg" in it)), where,
                    "an object with either \"do\" or \"svg\" + \"label\""):
            continue
        if "do" in it:
            if not need(it["do"] in MISUSE_GENERIC, f"{where}.do", f"one of {', '.join(MISUSE_GENERIC)}"):
                continue
            need(it["do"] not in seen, f"{where}.do", f"{it['do']!r} is listed twice")
            seen.add(it["do"])
            need(it["do"] != "rearrange" or lg.get("type") in (None, "symbol+wordmark"), f"{where}.do",
                 "rearrange needs a symbol+wordmark logo")
            continue
        svg = it.get("svg")
        need(_is_str(svg) and svg.lower().endswith(".svg") and not _is_rooted(svg)
             and ".." not in re.split(r"[\\/]", svg), f"{where}.svg",
             "relative path to an SVG in the set folder, e.g. logo/misuse-1.svg")
        need(_is_str(it.get("label")) and len(it["label"]) <= 90, f"{where}.label",
             "short negative instruction in the document language (<= 90 characters)")


def identity_problems(data, partial=False):
    """Every contract violation of data, in document order; [] when valid. Never raises for a JSON value.

    A broken structure is one problem: the checks inside it are skipped, independent sections are still checked.
    partial=True accepts a skeleton written by `brand.py init`: brand, set id and components must exist, the
    design sections (type, logo, mechanism) may still be empty.
    """
    col = _Collector()
    need = col.need
    if not need(isinstance(data, dict), "identity", "must be a JSON object"):
        return col.problems
    need(data.get("schema") == SCHEMA, "schema", f"must be {SCHEMA!r}")

    brand = data.get("brand")
    if need(isinstance(brand, dict), "brand", "must be an object"):
        need(_is_str(brand.get("name")), "brand.name", "required non-empty string")
        langs = brand.get("languages", ["en"])
        need(isinstance(langs, list) and langs and all(_is_str(x) for x in langs), "brand.languages",
             "non-empty list of language codes, e.g. [\"en\", \"tr\"]")
        dl = brand.get("doc_lang")
        need(dl is None or (isinstance(dl, str) and _LANG_CODE.match(dl)), "brand.doc_lang",
             "language code of the cards, board and kit text (BCP-47, e.g. \"tr\"); omit it to use languages[0]")

    st = data.get("set")
    if need(isinstance(st, dict), "set", "must be an object"):
        need(isinstance(st.get("id"), str) and _SET_ID.match(st["id"]), "set.id", "one capital letter A-Z")
        if not partial:
            for key in ("name", "mechanism", "expression_move"):
                need(_is_str(st.get(key)), f"set.{key}", "required non-empty string")

    axes = data.get("axes")
    if axes is None:
        axes = {}
    if need(isinstance(axes, dict), "axes", "must be an object"):
        for name, value in axes.items():
            if need(name in AXES, f"axes.{name}", f"unknown axis; use one of {', '.join(AXES)}"):
                need(isinstance(value, int) and -2 <= value <= 2, f"axes.{name}", "integer -2..+2")
        if not partial:
            need(2 <= len(axes) <= 4, "axes", "choose 2-4 decision axes for the brief")

    # mode of each component whose own entry passed its checks; only those components' sections are checked
    modes = {}
    comps = data.get("components")
    if need(isinstance(comps, dict), "components", "must be an object"):
        for c in components.names("set"):
            spec = components.get(c)
            comp = comps.get(c)
            if not need(isinstance(comp, dict), f"components.{c}", "must be an object"):
                continue
            mode_ok = need(comp.get("mode") in spec.modes, f"components.{c}.mode",
                           f"must be one of {', '.join(spec.modes)}")
            status_ok = need(comp.get("status") in STATUSES, f"components.{c}.status",
                             f"must be one of {', '.join(STATUSES)}")
            if not mode_ok:
                continue
            modes[c] = comp["mode"]
            if comp["mode"] == "keep" and status_ok:
                need(comp["status"] == "fixed", f"components.{c}.status", "a kept component is 'fixed'")
            if partial:
                continue
            if comp["mode"] == "keep":
                need(_is_str(comp.get("source")), f"components.{c}.source", "a kept component needs its source")
            if comp["mode"] == "refresh":
                need(_is_str(comp.get("source")), f"components.{c}.source", "a refreshed component needs its source")

    if partial:
        return col.problems

    for spec in components.ordered("check"):
        if spec.name in modes and spec.validate is not None:
            spec.validate(data, need)

    card = data.get("card")
    if card is not None and need(isinstance(card, dict), "card", "object like {\"ground\": \"light\"}"):
        g = card.get("ground", "light")
        need(_is_str(g) and not g.startswith("#"), "card.ground",
             "light, dark, or a palette role / brand id (never a raw hex)")

    audit = data.get("audit")
    if audit is not None and need(isinstance(audit, dict) and audit.get("schema") == AUDIT_SCHEMA, "audit",
                                  f"null or an object with schema {AUDIT_SCHEMA!r}"):
        findings = audit.get("findings")
        if need(isinstance(findings, list), "audit.findings", "list of findings"):
            for i, f in enumerate(findings):
                need(isinstance(f, dict) and f.get("severity") in SEVERITIES
                     and f.get("component") in components.finding_components(),
                     f"audit.findings[{i}]", "needs severity gate|warn|info and a component "
                     f"({', '.join(components.finding_components())})")

    for i, item in enumerate(_as_list(need, data.get("defaults_used"), "defaults_used")):
        need(isinstance(item, dict) and _is_str(item.get("id")), f"defaults_used[{i}].id", "required")
        if isinstance(item, dict):
            need(_is_str(item.get("why")), f"defaults_used[{i}].why",
                 "a brief-grounded reason (user request, empty competitor space, existing asset, constraint)")
    for i, item in enumerate(_as_list(need, data.get("rationale"), "rationale")):
        need(isinstance(item, dict) and _is_str(item.get("claim")), f"rationale[{i}].claim", "required")
        if isinstance(item, dict):
            need(item.get("evidence") in EVIDENCE, f"rationale[{i}].evidence", f"one of {', '.join(EVIDENCE)}")
    for i, item in enumerate(_as_list(need, data.get("derived"), "derived")):
        if need(isinstance(item, dict) and _is_str(item.get("file")), f"derived[{i}].file", "required"):
            req = item.get("requires", [])
            names = components.names("set")
            need(isinstance(req, list) and all(r in names for r in req), f"derived[{i}].requires",
                 f"list of {', '.join(names)}")
    return col.problems


def _mode(data, name):
    """The mode of a component whose entry passed its checks (the validate hooks are called only for those)."""
    return data["components"][name]["mode"]


def validate_type(data, need):
    """The type section: checked unless the type component is 'none' and the section is empty."""
    if _mode(data, "type") == "none" and not data.get("type"):
        return
    ty = data.get("type")
    if need(isinstance(ty, dict), "type", "must be an object"):
        need(ty.get("pairing_mode") in PAIRING_MODES, "type.pairing_mode",
             f"must be one of {', '.join(PAIRING_MODES)}")
        _check_face(ty.get("display"), "type.display", need)
        _check_face(ty.get("text"), "type.text", need)
        if ty.get("mono") is not None:
            _check_face(ty["mono"], "type.mono", need)


def validate_logo(data, need):
    """The logo section for a new or refreshed logo; its misuse list whenever there is one."""
    if _mode(data, "logo") in ("new", "refresh"):
        lg = data.get("logo")
        if need(isinstance(lg, dict), "logo", "must be an object"):
            _check_logo(lg, need)
    if isinstance(data.get("logo"), dict) and data["logo"].get("misuse") is not None:
        _check_misuse(data["logo"], need)


def validate_palette_ref(data, need):
    """The palette pointer and the palette_build options, unless the palette component is 'none'."""
    if _mode(data, "palette") == "none":
        return
    need(_is_str(data.get("palette")), "palette", "relative path to the set's palette.json")
    pb = data.get("palette_build")
    if pb is None:
        pb = {}
    if need(isinstance(pb, dict), "palette_build", "object of palette_build.py options"):
        unknown = set(pb) - {"strategy", "accent", "light_bg", "dark_bg", "neutral_tint", "neutral_chroma",
                             "extra"}
        need(not unknown, "palette_build", f"unknown option(s): {', '.join(sorted(unknown))}")


def _check_logo(lg, need):
    type_ok = need(lg.get("type") in LOGO_TYPES, "logo.type", f"must be one of {', '.join(LOGO_TYPES)}")
    need(_is_str(lg.get("concept")), "logo.concept", "one sentence")
    if type_ok:
        needs_symbol = lg["type"] in ("symbol+wordmark", "symbol")
        need(not needs_symbol or _is_str(lg.get("symbol")), "logo.symbol",
             f"a {lg['type']} logo needs a symbol SVG path, e.g. logo/symbol.svg")
        if lg["type"] == "monogram":
            mono = lg.get("monogram")
            need(isinstance(mono, dict) and _is_str(mono.get("letters")), "logo.monogram.letters", "required")
        elif lg["type"] != "symbol":
            wm = lg.get("wordmark")
            if wm is None or need(isinstance(wm, dict), "logo.wordmark", "must be an object"):
                if need(isinstance(wm, dict) and _is_str(wm.get("text")), "logo.wordmark.text", "required"):
                    need(wm.get("role", "display") in ("display", "text", "mono"), "logo.wordmark.role",
                         "display, text or mono")
                    need(wm.get("case", "as-is") in CASES, "logo.wordmark.case",
                         f"must be one of {', '.join(CASES)}")
    lockups = lg.get("lockups")
    need(lockups is None or (isinstance(lockups, list) and all(x in LOCKUPS for x in lockups)), "logo.lockups",
         f"list of {', '.join(LOCKUPS)}")
    colors = lg.get("colors")
    if colors is None:
        colors = {}
    if need(isinstance(colors, dict), "logo.colors", "must be an object"):
        for part, ref in colors.items():
            need(_is_str(ref) and not ref.startswith("#"), f"logo.colors.{part}",
                 "a palette role key or brand id, never a raw hex (the palette owns the values)")
    tags = lg.get("tags")
    need(tags is None or (isinstance(tags, list) and all(_is_str(t) for t in tags)), "logo.tags",
         "list of structure tags from assets/ai-defaults.json (e.g. literal-object, hidden-letter)")
    cs = lg.get("clear_space")
    if cs is None:
        cs = {"unit": "cap-height", "multiple": 1}
    if need(isinstance(cs, dict), "logo.clear_space", "must be an object"):
        need(cs.get("unit") in CLEAR_SPACE_UNITS, "logo.clear_space.unit",
             f"must be one of {', '.join(CLEAR_SPACE_UNITS)}")
    ms = lg.get("min_size")
    if ms is None:
        ms = {}
    if need(isinstance(ms, dict), "logo.min_size", "must be an object"):
        need(isinstance(ms.get("px", 24), int) and ms.get("px", 24) >= 8, "logo.min_size.px", "integer >= 8")


def validate_identity(data, partial=False):
    """Raise IdentityError listing every contract violation (one per line, .problems holds them); returns data
    unchanged when valid. See identity_problems for partial."""
    problems = identity_problems(data, partial=partial)
    if problems:
        raise IdentityError("\n".join(str(p) for p in problems), problems)
    return data


def _is_lang(v):
    return isinstance(v, str) and bool(_LANG_CODE.match(v))


def _is_str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def brief_problems(data):
    """Every contract violation of brief.json, in document order; [] when valid. Unknown keys are not errors."""
    col = _Collector()
    need = col.need
    if not need(isinstance(data, dict), "brief", "must be a JSON object"):
        return col.problems
    need(data.get("schema") == BRIEF_SCHEMA, "schema", f"must be {BRIEF_SCHEMA!r}")
    need(_is_str(data.get("brand")), "brand", "required non-empty string")
    if "languages" in data:
        langs = data["languages"]
        need(isinstance(langs, list) and langs and all(_is_lang(x) for x in langs), "languages",
             "non-empty list of language codes, e.g. [\"en\", \"tr\"]")
    if "doc_lang" in data:
        need(_is_lang(data["doc_lang"]), "doc_lang", "language code (BCP-47, e.g. \"tr\")")
    if "numbers" in data:
        need(isinstance(data["numbers"], bool), "numbers", "true or false")
    if "site" in data:
        need(data["site"] is None or isinstance(data["site"], str), "site", "a URL or folder path, or null")
    for key in ("tagline", "sector", "audience"):
        if key in data:
            need(isinstance(data[key], str), key, "must be a string")
    for key in ("attributes", "competitors", "axes"):
        if key in data:
            need(_is_str_list(data[key]), key, "must be a list of strings")
    names = components.names("set")
    if "components" in data and need(isinstance(data["components"], dict), "components", "must be an object"):
        for c, mode in data["components"].items():
            if need(c in names, f"components.{c}", f"unknown component; use one of {', '.join(names)}"):
                modes = components.get(c).modes
                need(mode in modes, f"components.{c}", f"must be one of {', '.join(modes)}")
    if "sources" in data and need(isinstance(data["sources"], dict), "sources", "must be an object"):
        for c, src in data["sources"].items():
            if need(c in names, f"sources.{c}", f"unknown component; use one of {', '.join(names)}"):
                need(_is_str(src), f"sources.{c}", "required non-empty string (path or URL of the existing asset)")
    if "sets" in data:
        n = data["sets"]
        need(isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 4, "sets", "integer 1..4")
    if "copy" in data and need(isinstance(data["copy"], dict), "copy", "must be an object"):
        cp = data["copy"]
        if "sentence" in cp:
            s = cp["sentence"]
            # any key: init writes a plain sentence beside per-language ones under "*"
            need(isinstance(s, str) or (isinstance(s, dict) and all(isinstance(v, str) for v in s.values())),
                 "copy.sentence", "a string, or an object of language code -> string")
        if "nav" in cp:
            need(_is_str_list(cp["nav"]), "copy.nav", "must be a list of strings")
        if "cta" in cp:
            need(isinstance(cp["cta"], str), "copy.cta", "must be a string")
    return col.problems


def component_entry(mode, source):
    """A fresh components entry for mode and source: keep -> fixed, none -> not_applicable, else proposed."""
    return {"mode": mode, "status": "fixed" if mode == "keep" else
            ("not_applicable" if mode == "none" else "proposed"), "source": source, "sha256": None}


def set_id_of(entry, index):
    """The set id of a sets.json entry: entry.identity.set.id when present, else the letter of its position."""
    ident = entry.get("identity") if isinstance(entry, dict) else None
    st = ident.get("set") if isinstance(ident, dict) else None
    sid = st.get("id") if isinstance(st, dict) else None
    return sid if sid is not None else chr(ord("A") + index)


def sets_problems(draft):
    """Every shape violation of sets.json (the drafted sets), in document order; [] when valid. Each set's
    identity is checked by identity_problems after the merge, not here."""
    col = _Collector()
    need = col.need
    if not need(isinstance(draft, dict), "draft", "must be a JSON object"):
        return col.problems
    need(draft.get("schema") == SETS_SCHEMA, "schema", f"must be {SETS_SCHEMA!r}")
    sets = draft.get("sets")
    if not need(isinstance(sets, list) and 1 <= len(sets) <= SETS_MAX, "sets",
                f"list of 1-{SETS_MAX} set entries"):
        return col.problems
    ids = [set_id_of(e, i) if isinstance(e, dict) and isinstance(e.get("identity"), dict) else None
           for i, e in enumerate(sets)]
    for i, entry in enumerate(sets):
        where = f"sets[{i}]"
        if not need(isinstance(entry, dict), where, "must be an object"):
            continue
        if need(isinstance(entry.get("identity"), dict), f"{where}.identity", "must be an object"):
            sid = ids[i]
            if need(isinstance(sid, str) and _SET_ID.match(sid), f"{where}.identity.set.id", "one capital letter A-Z"):
                other = next((j for j, x in enumerate(ids) if j != i and x == sid), None)
                need(other is None, f"{where}.identity.set.id", f"{sid!r} is used by sets[{other}] too")
        need(entry.get("palette") is None or isinstance(entry["palette"], dict), f"{where}.palette",
             "a palette object or null")
        for key in SET_SVG_FIELDS:
            need(entry.get(key) is None or isinstance(entry[key], str), f"{where}.{key}", "SVG text or null")
        need(entry.get("misuse_svgs") is None or isinstance(entry["misuse_svgs"], dict), f"{where}.misuse_svgs",
             "an object of file name -> SVG text, or null")
    return col.problems


def upcast(kind, data):
    """Bring data of one contract kind (a SCHEMAS key) up to the current schema, in memory; the file is never
    rewritten. Returns the same object when it is current, or not an object / without a string schema (the
    validator reports that). Raises IdentityError for a pre-release brand-color format or a newer brand-identity one."""
    if not isinstance(data, dict) or "schema" not in data:
        return data
    current = SCHEMAS[kind]
    schema = data["schema"]
    if schema == current or not isinstance(schema, str):
        return data
    if schema.startswith("brand-color/"):
        raise IdentityError(f"{kind} ({schema}) was written by the pre-release brand-color tool; that format is "
                            "not read. Start a new work folder with `brand.py init`.")
    prefix = f"brand-identity/{kind}@"
    if schema.startswith(prefix) and schema[len(prefix):].isdigit() \
            and int(schema[len(prefix):]) > int(current[len(prefix):]):
        raise IdentityError(f"{kind} was written by a newer brand-identity ({schema}); update the skill.")
    if (kind, schema) not in UPCASTS:
        return data
    out = copy.deepcopy(data)
    while out.get("schema") != current and (kind, out.get("schema")) in UPCASTS:
        out = UPCASTS[(kind, out["schema"])](out)
    return out


def utf8_console():
    """UTF-8 stdout/stderr so summaries with ✔ ✘ · print on Windows consoles (cp1252) when a CLI is called directly."""
    import sys
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def finding(id, component, severity, message, measured=None, threshold=None, suggested_fix=None, roles=None):
    """Build one finding in the shape every audit uses (docs/architecture.md section 3.5)."""
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}")
    if component not in components.finding_components():
        raise ValueError(f"component must be one of {components.finding_components()}")
    f = {"id": id, "component": component, "severity": severity, "measured": measured, "threshold": threshold,
         "message": message, "suggested_fix": suggested_fix}
    if roles:
        f["roles"] = list(roles)
    return f


def load_identity(path, partial=False):
    """Read and validate identity.json; returns the dict. Raises IdentityError naming the file and field."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        raise IdentityError(f"{path}: file not found") from None
    except json.JSONDecodeError as e:
        raise IdentityError(f"{path}: invalid JSON at line {e.lineno} column {e.colno}: {e.msg}") from None
    try:
        data = upcast("identity", data)
    except IdentityError as e:
        raise IdentityError(f"{path}: {e}") from None
    problems = identity_problems(data, partial=partial)
    if len(problems) == 1:
        raise IdentityError(f"{path}: {problems[0]}", problems)
    if problems:
        lines = [f"{path}: {len(problems)} contract problems"] + [f"  {p}" for p in problems]
        raise IdentityError("\n".join(lines), problems)
    return data


def save_identity(path, data, partial=False):
    """Validate, then write atomically (temp file + rename) with stable formatting."""
    validate_identity(data, partial=partial)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def set_dirs(work):
    """Set folders of a brand work folder, sorted by set id: [<work>/sets/A, <work>/sets/B, ...]."""
    root = os.path.join(work, "sets")
    if not os.path.isdir(root):
        return []
    return [os.path.join(root, d) for d in sorted(os.listdir(root))
            if _SET_ID.match(d) and os.path.isfile(os.path.join(root, d, "identity.json"))]


def work_dir_of(set_dir):
    """The brand work folder that contains a set folder (<work>/sets/A -> <work>)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(set_dir)))


# ---------------------------------------------------------------- AI-defaults reasons (defaults_used[])

DEFAULTS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "ai-defaults.json")


def default_aliases():
    """ai-defaults entry id -> names a model may use for it in defaults_used (the id, its logo tags, 'logo-' + tag)."""
    try:
        with open(DEFAULTS_FILE, encoding="utf-8") as fh:
            entries = json.load(fh).get("entries") or []
    except (OSError, ValueError):
        entries = []
    out = {}
    for e in entries:
        names = {e["id"]}
        for t in (e.get("match") or {}).get("logo_tags") or []:
            names |= {t, f"logo-{t}"}
        out[e["id"]] = names
    return out


def default_reason(identity, name):
    """The first defaults_used[] entry whose id is one of name's aliases, or None. name is an ai-defaults entry id or
    a logo tag; a tag's aliases are those of every entry carrying it plus the tag and 'logo-' + tag. Exact match only."""
    aliases = default_aliases()
    names = {name}
    for names_of_entry in aliases.values():
        if name in names_of_entry:
            names |= names_of_entry
    for item in identity.get("defaults_used") or []:
        if isinstance(item, dict) and item.get("id") in names:
            return item
    return None
