"""The model's draft (sets.json) and the brief (brief.json) -> one in-memory record per set, for `build` and `logos`.

sync() writes only what the components' sync hooks write (the logo's: the drafted drawings into sets/X/logo/);
identity.json and palette.json belong to the pipeline.
Each set's identity is the pipeline's own keys from identity.json (schema, brand, components, derived, audit), the
draft's other keys, the brief's brand fields and component modes/sources, merged before it is checked, so a key
dropped from sets.json leaves the identity and a source written in brief.json counts in the same build.

Public API: sync, sync_logo, merge_identity, component_states, read_draft, read_brief, DraftError.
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

import components  # noqa: E402
import identitylib  # noqa: E402

__all__ = ["sync", "sync_logo", "merge_identity", "component_states", "read_draft", "read_brief", "DraftError"]

PIPELINE_KEYS = ("schema", "brand", "components", "derived", "audit")
# brief.json key -> identity brand key
BRAND_FIELDS = (("brand", "name"), ("tagline", "tagline"), ("languages", "languages"), ("doc_lang", "doc_lang"),
                ("sector", "sector"), ("numbers", "numbers"), ("copy", "copy"))
SVG_FILES = (("symbol_svg", "symbol.svg"), ("symbol_small_svg", "symbol-small.svg"),
             ("wordmark_detail_svg", "wordmark-detail.svg"), ("app_icon_svg", "app-icon.svg"))
OPTIONAL_SVGS = ("wordmark_detail_svg", "app_icon_svg")  # dropping one from the draft removes its file


class DraftError(ValueError):
    """sets.json cannot be read as a draft at all (missing, not JSON, wrong shape or a newer format)."""


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def read_draft(work):
    """sets.json as a dict whose `sets` is a list of 1..SETS_MAX entries, each with a set id A-Z (explicit or by
    position); raises DraftError naming the file."""
    path = os.path.join(work, "sets.json")
    try:
        draft = _load(path)
    except FileNotFoundError:
        raise DraftError(f"{path}: not found (brand.py init creates it)") from None
    except json.JSONDecodeError as e:
        raise DraftError(f"{path}: invalid JSON at line {e.lineno} column {e.colno}: {e.msg}") from None
    except (OSError, UnicodeDecodeError) as e:
        raise DraftError(f"{path}: cannot be read: {e}") from None
    if not isinstance(draft, dict):
        raise DraftError(f"{path}: must be a JSON object")
    try:
        draft = identitylib.upcast("sets", draft)
    except identitylib.IdentityError as e:
        raise DraftError(f"{path}: {e}") from None
    sets = draft.get("sets")
    if not (isinstance(sets, list) and 1 <= len(sets) <= identitylib.SETS_MAX):
        raise DraftError(f"{path}: sets: list of 1-{identitylib.SETS_MAX} set entries")
    for i, entry in enumerate(sets):  # the id names the set's folder: a wrong one cannot be synced or built
        sid = identitylib.set_id_of(entry, i)
        if not (isinstance(sid, str) and re.fullmatch(r"[A-Z]", sid)):
            raise DraftError(f"{path}: sets[{i}].identity.set.id: one capital letter A-Z, got {sid!r}")
    return draft


def read_brief(work):
    """(brief, errors): ({}, []) without brief.json; ({}, ["brief: <why>"]) when it cannot be read as a brief;
    else the brief and one "brief: <path>: <message>" line per contract problem."""
    path = os.path.join(work, "brief.json")
    if not os.path.isfile(path):
        return {}, []
    try:
        brief = _load(path)
    except json.JSONDecodeError as e:
        return {}, [f"brief: {path}: invalid JSON at line {e.lineno} column {e.colno}: {e.msg}"]
    except (OSError, UnicodeDecodeError) as e:
        return {}, [f"brief: {path}: cannot be read: {e}"]
    if not isinstance(brief, dict):
        return {}, [f"brief: {path}: must be a JSON object"]
    try:
        brief = identitylib.upcast("brief", brief)
    except identitylib.IdentityError as e:
        return {}, [f"brief: {path}: {e}"]
    return brief, ["brief: " + str(p) for p in identitylib.brief_problems(brief)]


def merge_identity(base, draft_identity, brief, work):
    """One set's identity before it is checked: the pipeline's keys from base (identity.json, or None), the draft's
    other keys, the brief's brand fields and component modes/sources. Pure: neither input is changed."""
    if isinstance(base, dict):
        merged = {k: copy.deepcopy(base[k]) for k in PIPELINE_KEYS if k in base}
    else:
        merged = {"schema": identitylib.SCHEMA}
    merged.setdefault("brand", {})
    merged.setdefault("components", {})
    merged["palette"] = "palette.json"
    for k, v in (draft_identity or {}).items():
        if k not in PIPELINE_KEYS:
            merged[k] = copy.deepcopy(v)
    brief = brief if isinstance(brief, dict) else {}
    b = merged["brand"]
    if isinstance(b, dict):
        bad = [p.path for p in identitylib.brief_problems(brief)]  # a bad field is the brief's error, not copied
        for src, dst in BRAND_FIELDS:
            if brief.get(src) not in (None, "", [], {}) and \
                    not any(p == src or p.startswith(src + ".") for p in bad):
                b[dst] = copy.deepcopy(brief[src])
    if isinstance(merged["components"], dict):
        merged["components"].update(component_states(brief, merged["components"], work))
    return merged


def component_states(brief, old, work):
    """{component: components entry} after the brief: the brief is the full authority for the mode and source of
    every component it names (a source missing from brief.sources is dropped; the one exception is a kept,
    refreshed or absent logo without a source while WORK/site/logo.svg exists: that file is the source). A
    component the brief does not name (no brief, or a v1.0 brief without `components`) keeps its old entry. An
    entry whose mode and source do not change is returned as it was (status, sha256)."""
    brief = brief if isinstance(brief, dict) else {}
    old = old if isinstance(old, dict) else {}
    modes = brief.get("components") if isinstance(brief.get("components"), dict) else {}
    sources = brief.get("sources") if isinstance(brief.get("sources"), dict) else {}
    out = {}
    for c in identitylib.COMPONENTS:
        prev = old.get(c) if isinstance(old.get(c), dict) else {}
        if modes.get(c) in identitylib.MODES:
            mode, source = modes[c], sources.get(c) or None
            if c == "logo" and mode in ("keep", "refresh", "none") and not source and \
                    os.path.isfile(os.path.join(work, "site", "logo.svg")):
                source = "site/logo.svg"  # saved by `site extract`; the user's own mark
        else:
            mode, source = prev.get("mode") or "new", prev.get("source")
        if prev and prev.get("mode") == mode and prev.get("source") == source:
            out[c] = prev
        else:
            out[c] = identitylib.component_entry(mode, source)
    return out


def _write(path, text):
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _write_if_changed(target, svg, rec):
    old = None
    if os.path.isfile(target):
        with open(target, encoding="utf-8") as fh:
            old = fh.read()
    if old != svg:
        _write(target, svg)
        rec["written"].append(target)


def sync_logo(entry, rec, write):
    """The logo's sync hook: the draft's logo drawings into <set>/logo/ (only when changed; a dropped optional
    drawing is removed) and logo.symbol defaulting to the drafted symbol."""
    set_dir = rec["set_dir"]
    if write:
        os.makedirs(os.path.join(set_dir, "logo"), exist_ok=True)
    for key, name in SVG_FILES:
        svg = entry.get(key)
        target = os.path.join(set_dir, "logo", name)
        if write and not svg and key in OPTIONAL_SVGS and os.path.isfile(target):
            os.remove(target)  # the detail is optional: dropping it from the draft drops it from the build
            rec["written"].append(target)
            continue
        if write and isinstance(svg, str) and svg:
            _write_if_changed(target, svg, rec)
    # kit misuse drawings (logo.misuse[].svg): {"misuse-1": "<svg ...>"} -> logo/misuse-1.svg; sanitised by the kit
    mis = entry.get("misuse_svgs")
    mis = mis if isinstance(mis, dict) else {}  # not an object: sets_problems reports it
    for name, svg in mis.items():
        if not re.fullmatch(r"misuse-[A-Za-z0-9_-]{1,40}", str(name)) or not isinstance(svg, str) or not svg.strip():
            rec["errors"].append(f"misuse_svgs.{name}: keys are misuse-<n> and values SVG text")
            continue
        if write:
            _write_if_changed(os.path.join(set_dir, "logo", f"{name}.svg"), svg, rec)
    lg = rec["identity"].get("logo")
    if entry.get("symbol_svg") and isinstance(lg, dict) and not lg.get("symbol"):
        lg["symbol"] = "logo/symbol.svg"


def _read_base(set_dir, rec):
    """identity.json of the set (upcast), or None when there is none; a file that cannot be used is an error."""
    ip = os.path.join(set_dir, "identity.json")
    if not os.path.isfile(ip):
        return None
    try:
        base = _load(ip)
    except json.JSONDecodeError as e:
        rec["errors"].append(f"identity: {ip}: invalid JSON at line {e.lineno} column {e.colno}: {e.msg}")
        return None
    except (OSError, UnicodeDecodeError) as e:
        rec["errors"].append(f"identity: {ip}: cannot be read: {e}")
        return None
    if not isinstance(base, dict):
        rec["errors"].append(f"identity: {ip}: must be a JSON object")
        return None
    try:
        return identitylib.upcast("identity", base)
    except identitylib.IdentityError as e:
        rec["errors"].append(f"identity: {ip}: {e}")
        return None


def sync(work, sets=None, write=True):
    """Sync sets.json into the set folders. Returns one record per set:
    {id, set_dir, identity (merged, in memory), palette (built in memory when the draft's is partial),
    written: [paths], errors: [messages]}. Errors are prefixed: "identity: <path>: <message>" for each contract
    problem of the merged identity, "sets: ..." for the entry's shape, "brief: ..." for the brief, "palette: ...",
    "<component>: <message>" for a sync hook that raised. The components' sync hooks run in registration order after
    the merge and before the check; only they write (the logo's: its drawings, when they changed); write=False only
    reads. Raises DraftError."""
    draft = read_draft(work)
    brief, brief_errors = read_brief(work)
    shape = [str(p) for p in identitylib.sets_problems(draft)]
    general = ["sets: " + p for p in shape if not p.startswith("sets[")]  # e.g. the schema: every set's error
    wanted = {s.strip().upper() for s in sets} if sets else None
    records, by_id = [], {}
    for i, entry in enumerate(draft["sets"]):
        own = ["sets: " + p for p in shape if p.startswith(f"sets[{i}]")]
        sid = identitylib.set_id_of(entry, i)
        if wanted and sid not in wanted:
            continue
        if sid in by_id:  # a later entry with the same id: no record, its error goes to the first one
            by_id[sid]["errors"] += own
            continue
        entry = entry if isinstance(entry, dict) else {}
        ident_in = entry.get("identity") if isinstance(entry.get("identity"), dict) else {}
        set_dir = os.path.join(work, "sets", str(sid))
        rec = {"id": sid, "set_dir": set_dir, "identity": None, "palette": None, "written": [], "errors": []}
        by_id[sid] = rec
        merged = merge_identity(_read_base(set_dir, rec), ident_in, brief, work)
        rec["identity"] = merged
        for name in components.names():  # in registration order; a hook may change the identity before the check
            hook = components.get(name).sync
            if hook is None:
                continue
            try:
                hook(entry, rec, write)
            except Exception as e:  # noqa: BLE001 - one component's sync must not stop the others
                rec["errors"].append(f"{name}: {e}")
        merged = rec["identity"]
        rec["errors"] += ["identity: " + str(p) for p in identitylib.identity_problems(merged)]
        rec["errors"] += general + own + brief_errors
        partial = entry.get("palette") if isinstance(entry.get("palette"), dict) else None
        try:
            partial = identitylib.upcast("palette", partial)
        except identitylib.IdentityError as e:
            rec["errors"].append(f"sets: sets[{i}].palette: {e}")
            partial = None
        rec["palette"], perr = _palette_for(partial, set_dir, merged)
        if perr:
            rec["errors"].append(perr)
        records.append(rec)
    return records


def _palette_for(partial, set_dir, identity):
    """A palette with both modes for colouring the logo: the draft's if built, the set's palette.json when it is
    built from the same seeds, else built in memory with palette_build (nothing written)."""
    disk = None
    name = identity.get("palette")
    pp = os.path.join(set_dir, name if isinstance(name, str) and name else "palette.json")
    if os.path.isfile(pp):
        try:
            with open(pp, encoding="utf-8") as fh:
                disk = json.load(fh)
        except (OSError, json.JSONDecodeError):
            disk = None
    if partial is None:
        partial = disk
    if not partial:
        return None, "palette: no palette in sets.json or palette.json; colours fall back to placeholders"
    if (partial.get("modes") or {}).get("light") and (partial.get("modes") or {}).get("dark"):
        return partial, None
    opts = identity.get("palette_build") or {}

    def seeds(pal):  # the build lists extended colours in brand[] too (role "extended") and reorders the seeds
        return sorted(b.get("hex", "").lower() for b in pal.get("brand") or [] if b.get("role") != "extended")
    def norm(x):  # the build stores extras as canonical '#rrggbb'; '#9EA' or a hash-less spec must still match
        hx = str(x).split(":", 1)[0].strip()
        try:
            import colorlib
            return colorlib.normalize_hex(hx)
        except (ImportError, ValueError):
            return hx.lower()
    extra = {norm(x) for x in opts.get("extra") or []}
    if disk and (disk.get("modes") or {}).get("light") and seeds(disk) == seeds(partial) and \
            extra <= {x.get("hex", "").lower() for x in disk.get("extended") or []}:
        return disk, None
    try:
        import palette_build
        return palette_build.build_from_options(partial, opts), None
    except Exception as e:  # noqa: BLE001 - reported as a finding, the logo still builds with placeholders
        return partial, f"palette: could not build the partial palette in memory: {e}"
