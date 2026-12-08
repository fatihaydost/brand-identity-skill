#!/usr/bin/env python3
"""brand.py — the one entry point of the brand-identity skill.

Every command prints a short summary (data on stdout, diagnostics on stderr) and exits non-zero on failure.
Add --full for detail and --json for one JSON object on stdout (every command; a failure prints
{"ok": false, "error": "..."} when the command printed nothing else). See docs/architecture.md section 4.1.

Examples:
  python3 brand.py check
  python3 brand.py init "Moonvault" --sets 3 --site https://example.com
  python3 brand.py fonts search --class sans --exclude-defaults
  python3 brand.py fonts audit "IBM Plex Sans" --langs en,tr --numbers
  python3 brand.py schema sets
  python3 brand.py validate brand-identity/moonvault
  python3 brand.py logos brand-identity/moonvault
  python3 brand.py build brand-identity/moonvault
  python3 brand.py site apply brand-identity/moonvault https://example.com
  python3 brand.py mix brand-identity/moonvault A:type B:palette --as D
  python3 brand.py kit brand-identity/moonvault A
  python3 brand.py critique --site https://example.com
  python3 brand.py next brand-identity/moonvault

Every command but critique ends with one `next:` line naming the command to run next (on stderr with --json).
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pydeps  # noqa: E402

if __name__ == "__main__" and pydeps.needs_packages(sys.argv[1:]):
    pydeps.ensure()  # missing packages: re-run in uv's cached environment (or the fallback venv)

import components  # noqa: E402
import identitylib  # noqa: E402
import targets  # noqa: E402
import workflow  # noqa: E402

SKILL = os.path.dirname(HERE)


_requirements = pydeps.requirements


def _utf8():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _fail(msg, code=1):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def _module(name, what):
    """Import a sibling module that implements a command; explain clearly when it is missing."""
    if importlib.util.find_spec(name) is None:
        _fail(f"{what} needs scripts/{name}.py, which is not installed in this copy of the skill")
    if name == "site_preview":
        import site_preview as mod
    elif name == "font_audit":
        import font_audit as mod
    elif name == "logo_audit":
        import logo_audit as mod
    elif name == "pipeline":
        import pipeline as mod
    elif name == "kit_build":
        import kit_build as mod
    elif name == "precheck":
        import precheck as mod
    else:
        raise ValueError(f"no delegated command lives in {name!r}")
    return mod


_FOLD = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ç": "c", "Ç": "c", "ö": "o",
                      "Ö": "o", "ü": "u", "Ü": "u", "ß": "ss", "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe",
                      "Œ": "oe", "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "þ": "th", "Þ": "th"})


def slugify(name):
    """Folder name from a brand name; letters with diacritics fold to ASCII ("Şişdağı Çay" -> "sisdagi-cay")."""
    import unicodedata
    folded = unicodedata.normalize("NFKD", name.translate(_FOLD))
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    return s or "brand"


# ---------------------------------------------------------------- check

def cmd_check(args):
    """Python packages and a real browser start; --json: {ok, python: {module: bool}, browser: browserlib.check's dict}."""
    out = _human_out(args)
    python, lines = {}, []
    for mod, _req, feature in pydeps.MODULES:
        ok = importlib.util.find_spec(mod) is not None
        python[mod] = ok
        lines.append(f"[{'ok' if ok else '--'}] python: {mod}" + ("" if ok else f"  (needed for {feature})"))
    missing = [m for m, ok in python.items() if not ok]
    env = os.environ.get(pydeps.ENV_FLAG)
    if env:
        lines.append(f"[ok] python packages from {'uv (cached environment)' if env == 'uv' else pydeps.venv_dir()}")
    line, browser = _browser_line()
    lines.append(line)
    print("\n".join(lines), file=out)
    if missing:
        print("\n".join(pydeps.install_lines()), file=out)
    code = 1 if (missing or not browser["ok"]) else 0
    _print_json(args, code, python=python, browser=browser)
    return code


def _browser_line():
    """(lines, result) after starting the browser for real (about:blank over DevTools, then close): finding it is
    not enough, a container can have Chromium that cannot start. Every candidate tried before the one that starts
    gets a [--] line with its reason (at most four). result is browserlib.check's dict."""
    try:
        import browserlib
        r = browserlib.check(timeout=20)
        no_base = browserlib.no_socket_base()
    except Exception as exc:  # noqa: BLE001 - report, do not crash the health check
        return (f"[--] browser: the start-up check failed ({exc})",
                {"browser": None, "ok": False, "no_sandbox": False, "seconds": 0.0, "error": str(exc), "tried": []})
    if not r["browser"]:
        line = "[--] browser  (Chrome, Chromium, Edge or Brave; needed for every render)"
        return line + ("" if r["error"] == browserlib.NO_BROWSER else f"\n     {r['error']}"), r
    lines = [f"[--] browser: {t['browser']} does not start: {t['error']}" for t in r["tried"] if not t["ok"]][:4]
    if r["ok"]:
        how = ("; started only with --no-sandbox: this system has no usable Chrome sandbox (typical in a container), "
               "so the skill runs the browser without it" if r["no_sandbox"] else "")
        lines.append(f"[ok] browser: {r['browser']} (started in {r['seconds']:g} s{how})")
    else:
        lines.append("     Install Google Chrome or Chromium (in a container: the distribution's chromium package and its "
                     "libraries), or point BRAND_IDENTITY_BROWSER at a browser that starts.")
        if any("socket() failed" in t["error"] or "Operation not permitted" in t["error"] for t in r["tried"]):
            lines.append("     This environment forbids the Unix socket Chrome needs. A Chromium headless shell starts "
                         "without it: set BRAND_IDENTITY_BROWSER to one (Playwright installs it as "
                         "chromium_headless_shell).")
    if no_base:  # an error when nothing started, else a warning (the browser found a way)
        lines.append(f"[warn] {no_base}" if r["ok"] else f"     {no_base}")
    return "\n".join(lines), r


def _human_out(args):
    """Where a command's summary lines go: stdout, or stderr with --json (stdout is then one JSON object)."""
    return sys.stderr if getattr(args, "json", False) else sys.stdout


def _print_json(args, code, **fields):
    """With --json: {"ok": exit code 0, **fields} as one line on stdout."""
    if getattr(args, "json", False):
        print(json.dumps({"ok": code == 0, **fields}, ensure_ascii=False, default=str))


# ---------------------------------------------------------------- init

def _source_path(comp, val, work):
    """--source value -> a path: absolute, or relative to the current folder, else to the work folder (absolute in
    the brief). palette=#hex,#hex writes a locked partial palette (source/palette-kept.json)."""
    if comp == "palette" and val.strip().startswith("#"):
        hexes = [h.strip() for h in val.split(",") if h.strip()]
        names = ("Primary", "Accent", "Ground", "Extra 1", "Extra 2")
        data = {"schema": "brand-identity/palette@1", "name": "Kept", "direction": "the brand's existing colours",
                "brand": [{"id": f"brand-{i + 1}", "name": names[min(i, 4)], "hex": h, "source": "chosen",
                           "locked": True} for i, h in enumerate(hexes)]}
        os.makedirs(os.path.join(work, "source"), exist_ok=True)
        out = os.path.join(work, "source", "palette-kept.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        return "source/palette-kept.json"
    p = os.path.abspath(os.path.expanduser(val))
    if not os.path.exists(p) and not os.path.isabs(os.path.expanduser(val)):
        p = os.path.abspath(os.path.join(work, val))  # e.g. source/fonts/x.woff2, saved there by site extract
    if not os.path.exists(p):
        _fail(f"--source {comp}: {val} not found")
    return p


def _sentences(values):
    """--sentence 'text' or --sentence tr='metin' (repeatable) -> str or {lang: text}."""
    if not values:
        return ""
    out = {}
    for v in values:
        lang, sep, text = v.partition("=")
        if sep and 1 < len(lang) <= 8 and lang.replace("-", "").replace("_", "").isalpha() and " " not in lang:
            out[lang] = text
        else:
            out["*"] = v
    if list(out) == ["*"]:
        return out["*"]
    return out


def _skeleton(brand, set_id, languages, states, numbers=False, sources=None, doc_lang=None):
    comps = {c: identitylib.component_entry(states.get(c, "new"), (sources or {}).get(c))
             for c in components.names("set")}
    return {
        "schema": identitylib.SCHEMA,
        "brand": {"name": brand, "tagline": "", "languages": languages, "doc_lang": doc_lang or languages[0],
                  "sector": "", "numbers": numbers},
        "set": {"id": set_id, "name": "", "recommended": False, "mechanism": "", "expression_move": "",
                "differs_by": ""},
        "axes": {},
        "components": comps,
        "type": None, "logo": None, "palette": "palette.json",
        "defaults_used": [], "rationale": [], "derived": [], "audit": None,
    }


def _apply_states(path, brief, work):
    """Bring the component modes and sources of one set's identity.json into line with the brief, by the rule the
    build's merge uses (draft_sync.component_states).

    An entry whose mode and source already match is left as it is (status, sha256). Returns one line per change
    ("logo new -> none"), or a single "warn: ..." line when the file cannot be read or the result does not validate
    (the file is then left untouched)."""
    import draft_sync
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        return [f"warn: {path} not updated: {exc}"]
    if not isinstance(data, dict):
        return [f"warn: {path} not updated: expected a JSON object"]
    comps = data.get("components") if isinstance(data.get("components"), dict) else {}
    lines = []
    for c, entry in draft_sync.component_states(brief, comps, work).items():
        old = comps.get(c) if isinstance(comps.get(c), dict) else {}
        mode, source = entry["mode"], entry["source"]
        if old.get("mode") == mode and old.get("source") == source:
            continue
        comps[c] = entry
        if old.get("mode") != mode:
            lines.append(f"{c} {old.get('mode')} -> {mode}")
        if old.get("source") != source:
            lines.append(f"{c} source {old.get('source')} -> {source}")
    if not lines:
        return []
    data["components"] = comps
    try:
        identitylib.save_identity(path, data, partial=True)
    except identitylib.IdentityError as exc:
        return [f"warn: {path} not updated: {exc}"]
    return lines


def _read_brief(path):
    """The existing brief.json as a dict; {} when there is none (first init) or it cannot be read."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def cmd_init(args):
    if not 1 <= args.sets <= 4:
        _fail("--sets must be 1..4 (3 is the default; 4 is outside the token budget)")
    names = components.names("set")
    states = {}
    for item in args.state or []:
        comp, _, mode = item.partition("=")
        if comp not in names or mode not in components.get(comp).modes:
            modes = components.get(comp).modes if comp in names else identitylib.MODES
            _fail(f"--state {item!r}: use component=mode with component in {names} and mode in {modes}")
        states[comp] = mode
    work = os.path.abspath(os.path.join(args.root, slugify(args.name)))
    old_brief = _read_brief(os.path.join(work, "brief.json"))
    if os.path.exists(os.path.join(work, "brief.json")) and not args.force:
        _fail(f"{work} already exists; pass --force to rewrite brief.json (sets.json and set folders are kept; "
              "--reset-draft also replaces sets.json)")
    langs = [x.strip() for x in args.langs.split(",") if x.strip()] or ["en"]
    doc_lang = (args.doc_lang or langs[0]).strip()
    try:
        identitylib.validate_identity({"schema": identitylib.SCHEMA, "brand": {"name": args.name, "doc_lang": doc_lang},
                                       "set": {"id": "A"}, "components": {c: {"mode": "new", "status": "proposed"}
                                                                          for c in names}}, partial=True)
    except identitylib.IdentityError as exc:
        _fail(f"--doc-lang {doc_lang!r}: {exc}")
    os.makedirs(os.path.join(work, ".cache"), exist_ok=True)
    named_sources = {}
    for item in args.source or []:
        comp, _, val = item.partition("=")
        if comp not in names or not val:
            _fail(f"--source {item!r}: use component=path with component in {names} (palette=#hex,#hex too)")
        named_sources[comp] = _source_path(comp, val, work)
    # Components not named on this command line keep their state and source from the existing brief.
    old_comps = old_brief.get("components") if isinstance(old_brief.get("components"), dict) else {}
    old_sources = old_brief.get("sources") if isinstance(old_brief.get("sources"), dict) else {}
    states = {**{c: m for c, m in old_comps.items() if c in names and m in components.get(c).modes}, **states}
    sources = {**{c: v for c, v in old_sources.items() if c in names and v}, **named_sources}
    comps = {c: states.get(c, "new") for c in names}
    sentence = _sentences(args.sentence)
    split = lambda v: [x.strip() for x in (v or "").split(",") if x.strip()]  # noqa: E731
    brief = {"schema": identitylib.BRIEF_SCHEMA, "brand": args.name, "tagline": args.tagline or "",
             "site": args.site, "languages": langs, "doc_lang": doc_lang, "numbers": args.numbers, "components": comps, "sources": sources,
             "sets": args.sets, "sector": args.sector or "", "audience": args.audience or "",
             "attributes": split(args.attributes), "competitors": split(args.competitors), "axes": [],
             "copy": {"sentence": sentence, "nav": split(args.nav), "cta": args.cta or ""}}
    with open(os.path.join(work, "brief.json"), "w", encoding="utf-8") as fh:
        json.dump(brief, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    draft = {"schema": identitylib.SETS_SCHEMA, "sets": []}
    made = []
    for i in range(args.sets):
        sid = chr(ord("A") + i)
        sdir = os.path.join(work, "sets", sid)
        os.makedirs(os.path.join(sdir, "logo"), exist_ok=True)
        path = os.path.join(sdir, "identity.json")
        if not os.path.exists(path):
            identitylib.save_identity(path, _skeleton(args.name, sid, langs, states, args.numbers, sources, doc_lang),
                                      partial=True)
        made.append(path)
        draft["sets"].append({"identity": {"set": {"id": sid, "name": "", "recommended": False, "mechanism": "",
                                                   "expression_move": "", "differs_by": ""},
                                           "axes": {}, "type": None, "logo": None, "palette_build": {},
                                           "defaults_used": [], "rationale": []},
                              "palette": None, "symbol_svg": None, "symbol_small_svg": None})
    draft_path = os.path.join(work, "sets.json")
    if not os.path.exists(draft_path) or getattr(args, "reset_draft", False):
        with open(draft_path, "w", encoding="utf-8") as fh:
            json.dump(draft, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    out = _human_out(args)
    print(f"work: {work}", file=out)
    print(f"brief: {os.path.join(work, 'brief.json')}", file=out)
    print(f"draft: {draft_path}  (write every set here in one go; logos/build sync it into sets/X/)", file=out)
    for p in made:
        print(f"set: {p}", file=out)
    changes = {}
    if old_brief:
        for sdir in identitylib.set_dirs(work):
            for line in _apply_states(os.path.join(sdir, "identity.json"), brief, work):
                changes.setdefault(os.path.basename(sdir), []).append(line)
                print(f"set {os.path.basename(sdir)}: {line}", file=out)
    _print_json(args, 0, work=work, brief=os.path.join(work, "brief.json"), draft=draft_path, sets=made,
                changes=changes)
    return 0


# ---------------------------------------------------------------- delegated commands

def _delegate(module, func, what):
    def run(args):
        mod = _module(module, what)
        return getattr(mod, func)(args)
    return run


JSON_HELP = "one JSON object on stdout (ok + the result); the summary goes to stderr"


def build_parser():
    ap = argparse.ArgumentParser(prog="brand.py", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("Examples:")[1], formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="Python packages and browser")
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("init", help="create a brand work folder with set skeletons")
    p.add_argument("name")
    p.add_argument("--sets", type=int, default=3)
    p.add_argument("--site")
    p.add_argument("--langs", default="en", help="comma list of language codes the brand writes in")
    p.add_argument("--doc-lang", help="language of the cards, board and kit text (default: the first of --langs); "
                                      "independent of the brand's languages")
    p.add_argument("--numbers", action="store_true", help="the product shows figures (tabular figures check)")
    p.add_argument("--tagline")
    p.add_argument("--sector", help="the brand's field, written in the document language (it shows on cards and kit)")
    p.add_argument("--audience")
    p.add_argument("--attributes", help="comma list, e.g. 'warm,crafted,local'")
    p.add_argument("--competitors", help="comma list of names or URLs")
    p.add_argument("--sentence", action="append",
                   help="real brand copy for specimens and mocks; per language: --sentence en='...' --sentence pt='...'")
    names = "|".join(components.names("set"))
    p.add_argument("--source", action="append", metavar="COMPONENT=PATH",
                   help=f"existing asset for keep/refresh/none, COMPONENT one of {names}: logo=file.svg, "
                        "type=font file, palette=palette.json or palette=#hex,#hex")
    p.add_argument("--nav", help="comma list of 3-4 menu words for the site-header mock, e.g. 'Menu,Visit,Story'")
    p.add_argument("--cta", help="call-to-action label for the mock, e.g. 'Book a table'")
    p.add_argument("--state", action="append", metavar="COMPONENT=MODE",
                   help=f"{names} = new|refresh|keep|none (repeatable; default new)")
    p.add_argument("--root", default="brand-identity")
    p.add_argument("--force", action="store_true",
                   help="rewrite brief.json and the component modes of every set in an existing work folder")
    p.add_argument("--reset-draft", action="store_true", help="also replace sets.json with an empty draft")
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("site", help="read or apply to a live site")
    p.add_argument("action", choices=["extract", "competitors", "apply"])
    p.add_argument("targets", nargs="+", help="extract WORK URL | competitors WORK URL... | apply WORK [URL|mock[:t1,t2]]"
                                              " (URL WORK also works for extract and apply)")
    p.add_argument("--sets")
    p.add_argument("--full", action="store_true")
    p.add_argument("--ignore-cert-errors", action="store_true", dest="ignore_cert_errors",
                   help="accept an untrusted TLS certificate in the browser (your own local site with a "
                        "self-signed certificate only; logo downloads are still verified)")
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=_delegate("site_preview", "cli_site", "brand.py site"))

    p = sub.add_parser("fonts", help="search the font catalogue or audit a family")
    p.add_argument("action", choices=["search", "audit"])
    p.add_argument("query", nargs="*", help="search: words of a name; audit: one or more families or font files")
    p.add_argument("--class", dest="klass",
                   help="sans, serif, slab, mono, display, handwriting, geometric, grotesque, neo-grotesque, humanist, "
                        "rounded, didone, transitional, old-style, condensed, wide (aliases: grotesk, neo-grotesk, "
                        "garalde, script, extended); --class list prints them")
    p.add_argument("--mood")
    p.add_argument("--exclude-defaults", action="store_true")
    p.add_argument("--langs", default="en")
    p.add_argument("--numbers", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_delegate("font_audit", "cli_fonts", "brand.py fonts"))

    p = sub.add_parser("validate", help="every draft, brief, palette and font-name problem at once, no browser")
    p.add_argument("work")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_delegate("precheck", "cli_validate", "brand.py validate"))

    p = sub.add_parser("schema", help="a short field guide for sets.json (default), identity.json or brief.json")
    p.add_argument("kind", nargs="?", default="sets", choices=["sets", "identity", "brief"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_delegate("precheck", "cli_schema", "brand.py schema"))

    p = sub.add_parser("logos", help="build marks for all sets and render one contact sheet")
    p.add_argument("work")
    p.add_argument("--sets")
    p.add_argument("--full", action="store_true")
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=_delegate("logo_audit", "cli_logos", "brand.py logos"))

    p = sub.add_parser("build", help="full pipeline per set, cards, board and comparison table")
    p.add_argument("work")
    p.add_argument("--sets")
    p.add_argument("--full", action="store_true")
    p.add_argument("--force", action="store_true",
                   help="build every set and draw every card, the board and the review, ignoring .cache")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_delegate("pipeline", "cli_build", "brand.py build"))

    p = sub.add_parser("mix", help="new set from components of other sets")
    p.add_argument("work")
    p.add_argument("parts", nargs="+", help="e.g. A:logo A:type B:palette")
    p.add_argument("--as", dest="as_id", required=True)
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=_delegate("pipeline", "cli_mix", "brand.py mix"))

    p = sub.add_parser("kit", help="brand guidelines kit for the chosen set")
    p.add_argument("target", help="a set folder (WORK/sets/A), or the work folder")
    p.add_argument("set_id", nargs="?", metavar="SET", help="the set id when TARGET is the work folder")
    p.add_argument("--set", dest="set_opt", metavar="X", help="the set id, as SET")
    p.add_argument("--full", action="store_true")
    kit_targets = ", ".join(targets.names("kit"))
    sel = p.add_mutually_exclusive_group()
    sel.add_argument("--only", metavar="A,B", help=f"rebuild only these kit targets ({kit_targets})")
    sel.add_argument("--skip", metavar="A,B", help=f"rebuild every kit target but these ({kit_targets})")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_delegate("kit_build", "cli_kit", "brand.py kit"))

    p = sub.add_parser("critique", help="audit an existing identity")
    p.add_argument("--site")
    p.add_argument("--logo")
    p.add_argument("--fonts")
    p.add_argument("--palette")
    p.add_argument("--langs", default="en")
    p.add_argument("--full", action="store_true")
    p.add_argument("--json", action="store_true", help=JSON_HELP)
    p.set_defaults(func=_delegate("pipeline", "cli_critique", "brand.py critique"))

    p = sub.add_parser("next", help="the one command to run next in a work folder")
    p.add_argument("work")
    p.add_argument("--json", action="store_true", help="the step's fields: command, read, stop, why")
    p.set_defaults(func=workflow.cli_next)
    return ap


NO_NEXT_LINE = ("critique", "next")  # critique has no next step; next prints its own line


def _work_of(args):
    """The work folder a command names, as given (relative stays relative); None for check, fonts and schema."""
    if args.cmd == "init":
        return os.path.join(args.root, slugify(args.name))
    if args.cmd == "site":
        import site_preview  # imported by the command already
        return site_preview.parse_targets(args.action, args.targets)[0]
    if args.cmd == "kit":
        target = args.target
        if os.path.isfile(os.path.join(target, "identity.json")):  # a set folder: WORK/sets/X
            return os.path.dirname(os.path.dirname(os.path.normpath(target))) or os.curdir
        return target
    return getattr(args, "work", None)


def _print_next(args):
    """The next: line after a command (stderr with --json, where stdout is one JSON object)."""
    if args.cmd in NO_NEXT_LINE:
        return
    try:
        line = workflow.next_line(workflow.next_step(_work_of(args), args.cmd))
        stream = sys.stderr if getattr(args, "json", False) else sys.stdout
        stream.flush()
        print(line, file=stream)
    except Exception:  # noqa: BLE001 - the hint never turns a command's result into a crash
        pass


class _Watch:
    """A stream that passes every write through and remembers what it saw: whether anything reached stdout, and the
    first `error: ...` message on stderr (brand.py's, a module's or argparse's `prog: error: ...`). `passthrough` is
    the stream itself, for a child tool's relayed diagnostics: they reach the user but are not this command's error."""

    def __init__(self, stream):
        self._stream, self.wrote, self.error = stream, False, None
        self.passthrough = stream

    def write(self, text):
        if text.strip():
            self.wrote = True
        if self.error is None:
            m = re.search(r"(?:^|: )error: (.+)", text, re.MULTILINE)
            if m:
                self.error = m.group(1).strip()
        return self._stream.write(text)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def main(argv=None):
    """Run one command. With --json a failing command that printed nothing on stdout prints
    {"ok": false, "error": "<the message>"} there; without --json the streams are not touched."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--json" not in argv:
        return _main(argv)
    _utf8()
    real_out, real_err = sys.stdout, sys.stderr
    out, err = _Watch(real_out), _Watch(real_err)
    sys.stdout, sys.stderr = out, err
    code, crash = 1, None
    try:
        code = _main(argv)
        return code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        raise
    except BaseException as exc:
        crash = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        sys.stdout, sys.stderr = real_out, real_err
        if code and not out.wrote:
            real_out.write(json.dumps({"ok": False, "error": err.error or crash or f"exit {code}"},
                                      ensure_ascii=False) + "\n")
            real_out.flush()


def _main(argv):
    _utf8()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except identitylib.IdentityError as e:
        _fail(str(e))
    except subprocess.CalledProcessError as e:
        _fail(f"{' '.join(map(str, e.cmd))} exited with {e.returncode}")
    finally:  # also after an error exit (_fail, SystemExit)
        try:
            if "browserlib" in sys.modules:  # a light command never loads it
                sys.modules["browserlib"].close_sessions()
        finally:
            _print_next(args)


def _sigterm_exits():
    """POSIX: SIGTERM raises SystemExit(143), so finally blocks (the render session's close) and atexit run. The CLI
    entry only (browserlib.sigterm_exits() does the same for the other tools; brand.py does not load browserlib)."""
    if os.name != "posix":
        return
    import signal

    def _exit(_signum, _frame):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, _exit)


if __name__ == "__main__":
    _sigterm_exits()
    sys.exit(main())
