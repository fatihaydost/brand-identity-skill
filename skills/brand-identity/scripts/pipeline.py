"""The build pipeline behind `brand.py build`, `mix` and `critique` (docs/architecture.md sections 4.2, 1.2, 1.1).

build: sets.json -> per set (identity.json, palette build + audit, fonts + font audit, logo build + audit, defaults
check, card) -> cross-set cohesion -> board, review image and table (+ live site when the brief has one).
This module is the only writer of identity.json; the component modules return values.
"""
import argparse
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import colorlib  # noqa: E402
import components  # noqa: E402
import draft_sync  # noqa: E402
import identitylib  # noqa: E402
import sigterm  # noqa: E402
import workflow  # noqa: E402
from identitylib import finding  # noqa: E402

SKILL = os.path.dirname(HERE)
DEFAULTS = os.path.join(SKILL, "assets", "ai-defaults.json")
STDOUT_CAP = 1200
ROLES = ("display", "text", "mono")


def _json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _optional(name):
    try:
        if name == "typelib":
            import typelib as mod
        elif name == "font_audit":
            import font_audit as mod
        elif name == "site_preview":
            import site_preview as mod
        else:
            raise ValueError(f"{name!r} is not an optional sibling module")
    except ImportError:
        return None
    return mod


# ---------------------------------------------------------------- palette

def _built(pal):
    return bool(pal and pal.get("scales") and (pal.get("modes") or {}).get("light") and pal["modes"].get("dark"))


def build_palette(set_dir, ident, draft_palette, work):
    """Write the set's palette.json (built) and audit it. Returns (palette or None, findings)."""
    out = os.path.join(set_dir, ident.get("palette") or "palette.json")
    comp = (ident.get("components") or {}).get("palette") or {}
    mode, source = comp.get("mode", "new"), comp.get("source")
    findings = []
    partial = None
    if mode in ("keep", "none") and source:
        src = source if os.path.isabs(source) else os.path.join(work, source)
        data = _json(src)
        if data is None:
            return None, [finding("palette.source", "palette", "gate", f"cannot read palette source {source}")]
        if data.get("schema") == "brand-identity/palette@1":
            if _built(data):
                _write_json(out, data)
            else:
                partial = data
        else:  # a site extract: roles proposal -> seeds
            roles = (data.get("roles") or {})
            seeds = [v.get("hex") if isinstance(v, dict) else v for v in (roles.get("primary"), roles.get("accent"))]
            seeds = [s for s in seeds if s]
            if not seeds:
                return None, [finding("palette.source", "palette", "gate",
                                      f"{source} has no primary colour to keep", suggested_fix="confirm roles")]
            partial = {"schema": "brand-identity/palette@1", "name": "Current", "direction": "kept from the site",
                       "brand": [{"id": f"brand-{i + 1}", "name": n, "hex": h, "source": "measured", "locked": True}
                                 for i, (n, h) in enumerate(zip(("Primary", "Accent"), seeds))]}
    elif mode == "none":
        return None, []
    else:
        partial = draft_palette
        if mode == "refresh" and not partial and source:
            partial = _json(source if os.path.isabs(source) else os.path.join(work, source))
        if not partial:
            existing = _json(out)
            if _built(existing):
                partial = None
            else:
                return None, [finding("palette.missing", "palette", "gate", "no palette in sets.json for this set",
                                      suggested_fix="add a partial palette (brand[] seeds, name, direction)")]
    if partial is not None:
        if _built(partial):
            _write_json(out, partial)
        else:
            import palette_build
            try:
                with contextlib.redirect_stderr(io.StringIO()):  # build warnings are not shown to the user
                    built = palette_build.build_from_options(partial, ident.get("palette_build"))
            except (palette_build.BuildError, colorlib.PaletteError) as exc:
                return None, [finding("palette.build", "palette", "gate", str(exc))]
            _write_json(out, built)
    import palette_audit
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            palette_audit.audit_file(out, "identity")
    except colorlib.PaletteError:
        pass  # an unreadable palette gets no audit, as before; the card's own checks still run
    pal = _json(out)
    for f in ((pal or {}).get("audit") or {}).get("findings") or []:
        sev = f.get("severity") if f.get("severity") in identitylib.SEVERITIES else "info"
        findings.append(finding(f"palette.{f.get('id')}", "palette", sev, f.get("message", ""),
                                measured=f.get("measured"), threshold=f.get("threshold"),
                                suggested_fix=f.get("suggested_fix"), roles=f.get("roles")))
    return pal, findings


# ---------------------------------------------------------------- type

def build_type(set_dir, ident):
    """Resolve every role's font, write type/fonts.json, audit each distinct face. Returns findings."""
    ty = ident.get("type")
    comp = (ident.get("components") or {}).get("type") or {}
    if not ty or comp.get("mode") == "none" and not ty:
        return []
    typelib, font_audit = _optional("typelib"), _optional("font_audit")
    if not typelib or not font_audit:
        return [finding("type.modules", "type", "gate", "typelib/font_audit not installed")]
    brand = ident.get("brand") or {}
    langs = brand.get("languages") or ["en"]
    fonts, findings, seen = {}, [], set()
    for role in ROLES:
        face = ty.get(role)
        if not face:
            continue
        loc = dict(face.get("location") or {})
        loc.setdefault("wght", (face.get("weights") or [400])[0])
        try:
            path = typelib.resolve_font(face["family"], loc, face.get("source"), face.get("file"))
            fonts[role] = {"family": face["family"], "file": str(path), "location": loc,
                           "weights": face.get("weights"), "features": face.get("features") or []}
        except Exception as e:  # noqa: BLE001 - FontError and download errors become a gate with the reason
            findings.append(finding(f"type.{role}.resolve", "type", "gate", f"{face['family']}: {e}"))
            continue
        if face["family"] in seen:  # one audit per family; the text role's checks win when it has one
            continue
        seen.add(face["family"])
        roles_of = [r for r in ROLES if (ty.get(r) or {}).get("family") == face["family"]]
        audit_role = "text" if "text" in roles_of else role
        if audit_role == "text" and role != "text":  # measure at the text role's pinned location (e.g. opsz 16)
            tloc = dict((ty.get("text") or {}).get("location") or {})
            tloc.setdefault("wght", ((ty.get("text") or {}).get("weights") or [400])[0])
            loc = tloc
        wm_role = ((ident.get("logo") or {}).get("wordmark") or {}).get("role", "display")
        uses = ("web", "logo") if wm_role in roles_of or "display" in roles_of else ("web",)
        try:  # a user file is audited like a Google family: text measurements at `_text_location`, the WOFF2
            # estimate and the licence from the user's own file (never from a static instance in the font cache)
            for f in font_audit.audit(face["file"] if face.get("file") else face["family"], langs,
                                      numbers=bool(brand.get("numbers")) and audit_role == "text", uses=uses,
                                      role=audit_role, license=face.get("license"), location=loc):
                f = dict(f)
                f["id"] = f"type.{'+'.join(roles_of)}.{f['id'].removeprefix('type.')}"
                findings.append(f)
        except Exception as e:  # noqa: BLE001
            findings.append(finding(f"type.{role}.audit", "type", "gate", f"{face['family']}: {e}"))
    _write_json(os.path.join(set_dir, "type", "fonts.json"), fonts)
    return findings


# ---------------------------------------------------------------- defaults and cohesion

def _defaults():
    return _json(DEFAULTS, {"entries": []})


def _in(v, rng):
    return rng[0] <= v <= rng[1]


def _lch(colours):
    out = []
    for c in colours:
        try:
            out.append(colorlib.hex_to_oklch(c))
        except Exception:  # noqa: BLE001 - a malformed colour is the palette audit's business
            pass
    return out


def defaults_matches(ident, pal):
    """ids of ai-defaults entries this set matches. Only what the set chose counts: the palette's own brand[]
    colours (not derived UI tones, not --extra colours) and, for ground entries, the page background; kept
    components are the user's, so they never match."""
    data = _defaults()
    mode = lambda c: (((ident.get("components") or {}).get(c) or {}).get("mode"))  # noqa: E731
    fams = set()
    if mode("type") != "keep":
        fams = {((ident.get("type") or {}).get(r) or {}).get("family", "").lower() for r in ROLES} - {""}
    brand_lch, ground_lch = [], []
    if pal and mode("palette") != "keep":
        brand_lch = _lch([b.get("hex") for b in pal.get("brand") or [] if b.get("hex")])
        light = (pal.get("modes") or {}).get("light") or {}
        ground_lch = _lch([light.get("background")] if light.get("background") else [])
    tags = set((ident.get("logo") or {}).get("tags") or []) if mode("logo") != "keep" else set()
    hits = []
    for e in data.get("entries") or []:
        m = e.get("match") or {}
        pool = ground_lch if "ground" in e["id"] else brand_lch
        if any(f.lower() in fams for f in m.get("fonts") or []):
            hits.append(e["id"])
        elif any(_in(L, r["L"]) and _in(C, r["C"]) and _in(h % 360, r["h"]) for r in m.get("oklch_regions") or []
                 for (L, C, h) in pool):
            hits.append(e["id"])
        elif tags & set(m.get("logo_tags") or []):
            hits.append(e["id"])
    return hits


def defaults_findings(ident, hits):
    why = {h for h in hits if str((identitylib.default_reason(ident, h) or {}).get("why") or "").strip()}
    return [finding(f"default.{h}", "cohesion", "warn",
                    f"matches the AI-defaults list ({h}) without a brief-grounded reason",
                    suggested_fix="justify it in defaults_used[] from the brief, or change it")
            for h in hits if h not in why]


def competitor_findings(work, ident, pal):
    """Warn when one of the set's chosen brand colours sits within CIEDE2000 10 of a measured competitor's primary or
    accent (references/color.md: closer than that, the two read as the same colour). Kept palettes are exempt."""
    if not pal or (((ident.get("components") or {}).get("palette") or {}).get("mode")) == "keep":
        return []
    comp = _json(os.path.join(work, "site", "competitors.json"), {}) or {}
    rivals = []
    for site in comp.get("sites") or []:
        if site.get("status", "ok") != "ok":
            continue
        roles = site.get("roles") or {}
        for role in ("primary", "accent"):
            hx = roles.get(role)
            if isinstance(hx, str) and hx.startswith("#"):
                rivals.append((site.get("host") or site.get("url"), role, hx))
    out = []
    for b in pal.get("brand") or []:
        for host, role, hx in rivals:
            try:
                d = colorlib.delta_e2000(b["hex"], hx)
            except Exception:  # noqa: BLE001
                continue
            if d < 10:
                out.append(finding("cohesion.competitor-colour", "cohesion", "warn",
                                   f"{b.get('name', b['hex'])} {b['hex']} is ΔE2000 {d:.1f} from {host}'s {role} {hx}",
                                   measured=round(d, 1), threshold=10,
                                   suggested_fix="move lightness or hue until ΔE2000 >= 10, or say why sharing it is "
                                                 "deliberate"))
    return out


def cohesion_findings(states):
    """Cross-set warnings (heuristic, uncalibrated): sets should differ on >= 2 axes by >= 2 steps; at least one
    set should be free of AI-defaults matches. Axis values that are not integers (the set's contract gate says so)
    are left out."""
    out, close = [], []
    ids = sorted(states)
    num = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            xa, xb = (x if isinstance(x, dict) else {} for x in (states[a]["axes"], states[b]["axes"]))
            far = [k for k in set(xa) & set(xb) if num(xa[k]) and num(xb[k]) and abs(xa[k] - xb[k]) >= 2]
            if len(far) < 2:
                close.append(f"{a}–{b}")
    if close:
        out.append(finding("cohesion.sets-close", "cohesion", "warn",
                           f"sets too alike on the axes: {', '.join(close)} differ by 2+ steps on fewer than 2 axes "
                           "(heuristic)", measured=close, threshold="2 axes, 2 steps"))
    if len(ids) > 1 and all(states[s]["hits"] for s in ids):
        out.append(finding("cohesion.no-default-free-set", "cohesion", "warn",
                           "every set uses at least one AI-defaults item; build one set without any"))
    return out


# ---------------------------------------------------------------- per set

def _keep_checks(ident, work):
    out = []
    for c, comp in (ident.get("components") or {}).items():
        if comp.get("mode") != "keep" or not comp.get("source"):
            continue
        src = comp["source"] if os.path.isabs(comp["source"]) else os.path.join(work, comp["source"])
        if not os.path.isfile(src):
            out.append(finding(f"{c}.keep-source", c if c != "type" else "type", "gate",
                               f"kept {c} source not found: {comp['source']}"))
            continue
        sha = _sha_file(src)
        if comp.get("sha256") and comp["sha256"] != sha:
            out.append(finding(f"{c}.keep-changed", c, "gate", f"kept {c} source changed since intake",
                               measured=sha[:12], threshold=comp["sha256"][:12]))
        comp["sha256"] = comp.get("sha256") or sha
    return out


def _audit(ident, findings, hits):
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in identitylib.SEVERITIES}
    ident["audit"] = {"schema": identitylib.AUDIT_SCHEMA, "passed": counts["gate"] == 0, "counts": counts,
                      "findings": findings, "defaults": {"matched": hits or []}}


def _contract_gate(message):
    return finding("identity.contract", "cohesion", "gate", message)


def _save(state, findings):
    """Audit the identity with `findings` and validate it (each contract problem not yet among the findings joins
    the audit as a gate), then write identity.json only when its content differs from the file on disk. Returns
    the findings."""
    ident = state["ident"]
    _audit(ident, findings, state.get("hits"))
    known = {f["message"] for f in findings if f["id"] == "identity.contract"}
    new = [str(p) for p in identitylib.identity_problems(ident) if str(p) not in known]
    if new:  # keep the draft visible on the FAILED card; the gates say why
        findings = findings + [_contract_gate(m) for m in new]
        _audit(ident, findings, state.get("hits"))
    if _json(state["path"]) != json.loads(json.dumps(ident)):
        _write_json(state["path"], ident)
    return findings


def error_finding(id, component, exc):
    """A gate for an exception that one set, component or render raised; the rest of the build goes on."""
    return finding(id, component, "gate", f"{type(exc).__name__}: {exc}",
                   suggested_fix="see the message; other sets were built")


def build_palette_component(ctx):
    """The palette's build hook: palette.json built and audited; fills ctx.palette and the record's palette."""
    pal, findings = build_palette(ctx.set_dir, ctx.ident, (ctx.entry or {}).get("palette"), ctx.work)
    ctx.palette = pal
    if pal is not None:
        ctx.rec["palette"] = pal
    return findings


def build_type_component(ctx):
    """The type's build hook: type/fonts.json and the font audits."""
    return build_type(ctx.set_dir, ctx.ident)


def build_logo_component(ctx):
    """The logo's build hook: logo/build/ and the logo audit, coloured with the record's palette."""
    import logo_audit
    _manifest, findings = logo_audit.build_set(ctx.rec)
    return [f for f in findings if f["id"] != "logo.sync"]  # sync errors are already gates in build_set


def build_set(work, rec, entry, brief=None):
    """Build one synced set record (draft_sync.sync: the brief is already merged into rec["identity"]): the
    components' build hooks in their build order, then the defaults and competitor checks."""
    set_dir, ident = rec["set_dir"], rec["identity"]
    ipath = os.path.join(set_dir, "identity.json")
    findings = []
    for e in rec.get("errors") or []:
        if e.startswith("identity: "):
            findings.append(_contract_gate(e[len("identity: "):]))
        elif not e.startswith("palette"):
            findings.append(finding("identity.sync", "cohesion", "gate", e))
    findings += _keep_checks(ident, work)
    ctx = components.BuildCtx(work=work, set_dir=set_dir, ident=ident, entry=entry, brief=brief or {}, rec=rec)
    for spec in components.ordered("build"):
        if spec.build is None:
            continue
        try:
            findings += spec.build(ctx)
        except Exception as exc:  # noqa: BLE001 - one component's crash is that component's gate
            findings.append(error_finding(f"{spec.name}.error", spec.name, exc))
    pal = ctx.palette
    hits = defaults_matches(ident, pal)
    findings += defaults_findings(ident, hits)
    findings += competitor_findings(work, ident, pal)
    return {"id": rec["id"], "dir": set_dir, "path": ipath, "ident": ident, "findings": findings, "hits": hits,
            "axes": ident.get("axes") or {}}


def _card_sha(set_dir, ident):
    """identity_card.inputs_sha with the identity in memory, or None when it cannot be computed."""
    import identity_card
    try:
        return identity_card.inputs_sha(set_dir, ident)
    except Exception:  # noqa: BLE001 - the card render then says what is wrong
        return None


def _cards(states, cross, skipped, force=False):
    """Audit every set in memory and draw the cards that are not fresh (card.png drawn from inputs with the same hash,
    as the card cache records; `force` draws them all) together: identity_card.render_many. Writes each identity.json
    (only when changed) and sets each state's "final" (findings) and "card" (card findings); returns {set dir: inputs
    hash of the card on disk, None when unknown or the render failed}."""
    import identity_card
    stale = []
    for st in states:  # first every set's audit and identity.json: a card reads identity.json from disk
        _audit(st["ident"], st["findings"] + cross, st.get("hits"))
        st["card"] = None if force else identity_card.fresh_findings(st["dir"], _card_sha(st["dir"], st["ident"]))
        if st["card"] is not None:
            skipped.append(f"sets/{st['id']}/card.png")
        else:
            _save(st, st["findings"] + cross)
            stale.append(st)
    try:
        drawn = identity_card.render_many([st["dir"] for st in stale]) if stale else {}
    except Exception as exc:  # noqa: BLE001 - every stale card's card.render-error, the build goes on
        drawn = {st["dir"]: exc for st in stale}
    hashes = {}
    for st in states:
        r = drawn.get(st["dir"])
        if isinstance(r, Exception):
            st["card"] = [error_finding("card.render-error", "card", r)]
        elif r is not None:
            st["card"] = r["findings"]
        h = hashes[st["dir"]] = identity_card.card_sha(st["dir"])  # the card actually on disk; None after a failure
        ident = st["ident"]
        req = [c for c in components.names("set")
               if ((ident.get("components") or {}).get(c) or {}).get("mode") != "none"]
        ident["derived"] = [{"file": "card.png", "requires": req, "inputs_sha256": h}]
        st["final"] = _save(st, st["findings"] + cross + [f for f in st["card"] if f["severity"] != "info"])
    return hashes


def _failed_state(rec, exc):
    """State of a set whose build raised: one build.error gate on the first component the card shows."""
    ident = rec["identity"]
    comps = ident.get("components") or {}
    comp = next((c for c in components.names("set") if (comps.get(c) or {}).get("mode") in ("new", "refresh")),
                "cohesion")
    return {"id": rec["id"], "dir": rec["set_dir"], "path": os.path.join(rec["set_dir"], "identity.json"),
            "ident": ident, "findings": [error_finding("build.error", comp, exc)], "hits": [],
            "axes": ident.get("axes") or {}}


def _board(work, cards=None, rerender=False, redraw_board=False):
    """identity_board.render, or {"error": message} when it raises (the summary says so; the exit is 1)."""
    import identity_board
    try:
        return identity_board.render(work, cards=cards, rerender=rerender, redraw_board=redraw_board)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _set_hash(work, set_dir, entry, brief):
    """set_inputs_sha, or None when an input cannot be read."""
    import freshness
    try:
        ident = _json(os.path.join(set_dir, "identity.json"))
        if not isinstance(ident, dict):
            return None
        fonts_path = os.path.join(set_dir, "type", "fonts.json")
        fonts = _json(fonts_path) if os.path.exists(fonts_path) else {}
        if not isinstance(fonts, dict) or not all(isinstance(f, dict) for f in fonts.values()):
            return None
        logo_dir = os.path.join(set_dir, "logo")
        rels = sorted(os.path.relpath(os.path.join(d, n), logo_dir).replace(os.sep, "/")
                      for d, _dirs, names in os.walk(logo_dir) for n in names)
        comps = ident.get("components") if isinstance(ident.get("components"), dict) else {}
        sources = []
        for c in components.names("set"):
            src = (comps.get(c) or {}).get("source") if isinstance(comps.get(c), dict) else None
            sources.append(src if not src or os.path.isabs(src) else os.path.join(work, src))
        ty = ident.get("type") if isinstance(ident.get("type"), dict) else {}
        user_fonts = [os.path.expanduser(ty[r]["file"]) for r in ROLES  # as typelib.resolve_font opens them
                      if isinstance(ty.get(r), dict) and ty[r].get("file")]
        fa = _optional("font_audit")
        siblings = sorted({q for p in user_fonts if fa and os.path.isfile(p) for q in fa.sibling_files(p)})
        files = [os.path.join(set_dir, ident.get("palette") or "palette.json"), fonts_path,
                 *(fonts[r].get("file") for r in sorted(fonts)), *user_fonts, *siblings,
                 *(os.path.join(logo_dir, r) for r in rels if not r.lower().endswith(".png")), *sources,
                 os.path.join(work, "site", "logo.svg"), os.path.join(work, "site", "competitors.json")]
        return freshness.sha_json({"entry": entry, "brief": brief,
                                   "identity": {k: v for k, v in ident.items() if k not in ("audit", "derived")},
                                   "logo": rels, "font_siblings": siblings, "files": freshness.sha_files(files),
                                   "tool": freshness.tool_fingerprint()})
    except Exception:  # noqa: BLE001 - an input we cannot read makes the set stale
        return None


def set_inputs_sha(work, set_dir, entry, brief):
    """Hash of everything one set's build reads and writes: its sets.json entry and the brief as given, its
    identity.json without the audit and derived (those depend on other sets and the card), the bytes of
    palette.json, type/fonts.json and each font file it lists, each role's own font file (`type.<role>.file`; a
    variable one is listed in fonts.json only as its cached instance) with the names and bytes of the font and
    licence files beside it (font_audit reads those for the weight count and the licence), every non-PNG file under
    logo/ (all file names under logo/; PNGs by name only: they are generated and not byte-deterministic, and a kept
    raster logo is byte-hashed through `components.logo.source`), each component's source file, site/logo.svg and
    site/competitors.json, and the tool fingerprint. An input that cannot be read gives a value no other call
    returns (the set counts as stale)."""
    return _set_hash(work, set_dir, entry, brief) or "unreadable:" + os.urandom(16).hex()


def _build_cache_path(work, sid):
    return os.path.join(work, ".cache", "build", f"{sid}.json")


def _cached_build(work, sid, h):
    """<work>/.cache/build/<SET>.json when it records inputs hashing to `h` and is well formed, else None."""
    import freshness
    data = freshness.read_cache(_build_cache_path(work, sid))
    if not (h and isinstance(data, dict) and data.get("inputs_sha256") == h and isinstance(data.get("findings"), list)
            and isinstance(data.get("hits"), list)):
        return None
    if not all(isinstance(f, dict) and f.get("severity") in identitylib.SEVERITIES and "id" in f and "message" in f
               for f in data["findings"]):
        return None
    return data


def _record_build(work, st, entry, brief):
    """After a finished set build without a gate, record its findings with the hash of its inputs as they are now
    (after the last identity.json write), so the next build sees the same state and skips it."""
    import freshness
    if any(f["severity"] == "gate" for f in st["build_findings"]):
        return
    h = _set_hash(work, st["dir"], entry, brief)
    if h:
        try:
            freshness.write_if_changed(_build_cache_path(work, st["id"]), {
                "inputs_sha256": h, "findings": st["build_findings"], "hits": st["hits"]})
        except OSError:
            pass


def mixed_finding(sid, mixed_from):
    """cohesion.mixed for a set brand.py mix made (identity.set.mixed_from: {component: set id}), else None."""
    if not (isinstance(mixed_from, dict) and mixed_from):
        return None
    names = ", ".join(f"{c} from {s}" for c, s in mixed_from.items())
    return finding("cohesion.mixed", "cohesion", "warn",
                   f"set {sid} mixes parts ({names}); the mechanism may no longer hold")


def run_build(work, sets=None, site=True, force=False):
    """A set made by brand.py mix gets cohesion.mixed before the audit (disk and card), on every build.
    A set whose inputs hash (set_inputs_sha) matches its build record is not built again; force builds every set and
    draws every card, the board and the review. The first set that is built starts the render browser in the
    background (browserlib.prestart); a build that builds no set starts none. The start is keyed to "a set is built",
    not to "something will be drawn": a rebuilt set whose card hash is unchanged (its card comes from the cache) or
    built sets that all fail before their card start a browser no render uses (about 1 s of CPU)."""
    records = draft_sync.sync(work, sets)  # raises draft_sync.DraftError when sets.json cannot be read
    entries = {}
    for i, e in enumerate(draft_sync.read_draft(work)["sets"]):
        entries.setdefault(identitylib.set_id_of(e, i), e)  # a repeated id has no record: the first entry wins
    brief, _errors = draft_sync.read_brief(work)  # the errors are already on every record
    states, prestarted = {}, False
    for rec in records:
        sigterm.check()  # a SIGTERM whose SystemExit was swallowed stops the build between sets
        sid, entry = rec["id"], entries.get(rec["id"])
        # an error from another entry or the top level of sets.json is not in the set's hash: build it and gate
        blocking = any(not e.startswith("palette: ") for e in rec.get("errors") or [])
        cached = None if force or blocking else _cached_build(work, sid, _set_hash(work, rec["set_dir"], entry, brief))
        if cached is not None:
            ident = rec["identity"]
            st = {"id": sid, "dir": rec["set_dir"], "path": os.path.join(rec["set_dir"], "identity.json"),
                  "ident": ident, "findings": list(cached["findings"]), "hits": list(cached["hits"]),
                  "axes": ident.get("axes") or {}, "built": False}
        else:
            if not prestarted:  # the cards' browser starts and warms up while the sets build
                import browserlib
                browserlib.prestart()
                prestarted = True
            try:  # what is built below no longer matches the record until the build finishes
                os.remove(_build_cache_path(work, sid))
            except OSError:
                pass
            try:
                st = build_set(work, rec, entry, brief)
                st["build_findings"] = list(st["findings"])
            except Exception as exc:  # noqa: BLE001 - one set's crash must not take down the others
                st = _failed_state(rec, exc)
            st["built"] = True
        mixed = mixed_finding(sid, ((rec.get("identity") or {}).get("set") or {}).get("mixed_from"))
        st["findings"] += [mixed] if mixed else []
        states[rec["id"]] = st
    for st in states.values():  # every set's identity.json exists before any card counts the sets
        if not os.path.isfile(st["path"]):
            _save(st, list(st["findings"]))
    all_states = dict(states)
    for d in identitylib.set_dirs(work):  # sets not rebuilt this time still count for cohesion
        sid = os.path.basename(d)
        if sid not in all_states:
            ident = _json(os.path.join(d, "identity.json"), {})
            ident = ident if isinstance(ident, dict) else {}
            axes = ident.get("axes")
            all_states[sid] = {"axes": axes if isinstance(axes, dict) else {},
                               "hits": defaults_matches(ident, _json(os.path.join(d, "palette.json")))}
    cross = cohesion_findings(all_states)
    skipped, cards = [], {}
    sigterm.check()
    hashes = _cards(list(states.values()), cross, skipped, force)
    for st in states.values():
        cards[os.path.abspath(st["dir"])] = {"findings": st["card"], "inputs_sha256": hashes[st["dir"]]}
        if "build_findings" in st:
            _record_build(work, st, entries.get(st["id"]), brief)
    site_line = None
    sigterm.check()
    if site and brief.get("site") and _optional("site_preview"):
        import site_preview
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                code = site_preview.cli_site(argparse.Namespace(action="apply", targets=[work, brief["site"]],
                                                                sets=",".join(sets) if sets else None, full=False,
                                                                board=False))
        except SystemExit as e:  # a missing driver or an unreachable site must not swallow the build summary
            if e.code == sigterm.EXIT:  # SIGTERM (the CLI's handler): the command stops
                raise
            code = e.code if isinstance(e.code, int) else 1
        except Exception as e:  # noqa: BLE001
            code, buf = 1, io.StringIO(str(e))
        last = ([x for x in buf.getvalue().strip().splitlines() if not x.startswith(site_preview.SITE_TEXT_PREFIX)]
                or [""])[-1][:120]  # never a line of the page's own text in the build summary
        site_line = f"site: {'applied' if code == 0 else 'apply failed: ' + last} ({brief['site']})"
    # once, after the site shots it shows; a --sets force redraws the board but not the other sets' cards
    sigterm.check()
    board = _board(work, cards, rerender=force and not sets, redraw_board=force)
    board["skipped"] = skipped + (board.get("skipped") or [])
    if not board.get("error"):
        _touch_board_record(work)
    return states, board, site_line


def _touch_board_record(work):
    """Make .cache/board.json newer than sets.json and brief.json after a build that drew or kept the board: the
    record is rewritten only when the board changes, and `brand.py next` compares its mtime with the inputs'.
    The hash in it (what the board cache decides) is not changed."""
    import identity_board
    try:
        os.utime(identity_board.board_cache(work))
    except OSError:
        pass  # no record (the board's inputs could not be hashed): next asks for a build again, as it should


def _shown(path, cwd):
    """path relative to cwd, or None when it is not under cwd (another drive on Windows, or a `..` path)."""
    try:
        rel = os.path.relpath(path, cwd)
    except ValueError:
        return None
    return None if rel == os.pardir or rel.startswith(os.pardir + os.sep) else rel


def _is_temporary(work, tmp=None):
    """True when the work folder (symlinks resolved) is inside the system temp directory."""
    real, base = os.path.realpath(work), os.path.realpath(tmp or tempfile.gettempdir())
    try:
        return os.path.commonpath([real, base]) == base
    except ValueError:
        return False


def board_paths(work, board, cwd=None, tmp=None):
    """`build --json` board fields: path (relative to cwd, else absolute), abs and temporary."""
    cwd = cwd or os.getcwd()
    abs_ = os.path.abspath(board["board"])
    return {"path": _shown(abs_, cwd) or abs_, "abs": abs_, "temporary": _is_temporary(work, tmp)}


def board_lines(work, board, cwd=None, tmp=None):
    """The review and board lines of the build summary, relative to cwd where the path is under it, and a warning
    when the work folder is in the system temp directory, where the user cannot find board.png. No lines on a
    board error."""
    if board.get("error"):
        return []
    cwd = cwd or os.getcwd()
    review, png, table = (os.path.abspath(board[k]) for k in ("review", "board", "table"))
    rel = _shown(png, cwd)
    lines = [f"review: {_shown(review, cwd) or review}",
             f"board: {rel} · {png} · table: {_shown(table, cwd) or table}" if rel else
             f"board: {png} · table: {_shown(table, cwd) or table}"]
    if _is_temporary(work, tmp):
        lines.append(f"warn work.temporary: the work folder is in the system temp directory "
                     f"({tmp or tempfile.gettempdir()}); the user cannot find it there. Copy board.png (and any sheet "
                     f"you want an opinion on) into the user's project and give that path.")
    return lines


def _summary(states, board, site_line, work, full=False):
    lines = []
    failed = False
    for sid in sorted(states):
        st = states[sid]
        fs = st.get("final") or st["findings"]
        g = [f for f in fs if f["severity"] == "gate"]
        w = [f for f in fs if f["severity"] == "warn"]
        failed = failed or bool(g)
        s = st["ident"].get("set") or {}
        star = "*" if s.get("recommended") else " "
        lines.append((None, f"{sid}{star} {s.get('name', '')} · {'✘ ' + str(len(g)) + ' gate' if g else '✔'} · "
                            f"{len(w)} warn · defaults: {', '.join(st['hits']) or 'none'}"))
        for rank, f in enumerate(fs if full else g[:3]):
            lines.append((rank, f"  {f['severity'].upper()} {f['id']}: {f['message']}"[:170]))
    i18n = next((f for sid in sorted(states) for f in (states[sid].get("final") or states[sid]["findings"])
                 if f.get("id") == "i18n.missing"), None)
    if i18n:  # once for the run: the labels of every output are affected, not one set
        lines.append((0, f"warn i18n.missing: {i18n['message']}"[:170]
                      + f" → {i18n.get('suggested_fix') or ''}"[:200]))
    tail = []  # board, review and site lines survive the cap
    if board.get("error"):
        failed = True
        tail.append(f"board: failed: {board['error']}"[:300])
    else:
        tail += board_lines(work, board)
        tail += [f"{f['severity']} {f['id']}: {f['message']}"[:300] for f in board.get("board_findings") or []
                 if f["id"] == "board.set-unreadable"]
    if site_line:
        tail.append(site_line)
    text = "\n".join([t for _, t in lines] + tail)
    if not full and len(text.encode()) > STDOUT_CAP:
        room = max(STDOUT_CAP - len("\n".join(tail).encode()) - 60, 300)
        text = "\n".join(_fit(lines, room) + ["... details: sets/X/identity.json audit (--full)"] + tail)
    return text, failed


def _fit(lines, room):
    """The summary lines that fit in room bytes, in their order: every set's result line (rank None) whatever its
    size, then detail lines by rank (each set's first gate before any set's second) while they fit. Long work
    paths make the board lines kept after the cap long; they must not push a set's result off stdout."""
    keep = {i for i, (rank, _) in enumerate(lines) if rank is None}
    used = sum(len(lines[i][1].encode()) + 1 for i in keep)
    for i in sorted((i for i in range(len(lines)) if i not in keep), key=lambda i: (lines[i][0], i)):
        size = len(lines[i][1].encode()) + 1
        if used + size <= room:
            keep.add(i)
            used += size
    return [text for i, (_, text) in enumerate(lines) if i in keep]


def cli_build(args):
    identitylib.utf8_console()
    work = os.path.abspath(args.work)
    sets = [s.strip().upper() for s in (getattr(args, "sets", None) or "").split(",") if s.strip()] or None
    if not os.path.isfile(os.path.join(work, "sets.json")):
        print(f"error: {work}/sets.json not found (run brand.py init)", file=sys.stderr)
        return 2
    import identity_card
    n0 = len(identity_card.RENDERS)
    try:
        states, board, site_line = run_build(work, sets, force=getattr(args, "force", False))
    except draft_sync.DraftError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        out = {sid: {"findings": st.get("final"), "defaults": st["hits"], "built": st["built"]}
               for sid, st in states.items()}
        out["_build"] = {   # build-level fields under one key, so every other key is a set id
            "rendered": [os.path.relpath(p, work).replace(os.sep, "/") for p in identity_card.RENDERS[n0:]],
            "skipped": board.get("skipped") or [],
            "board": {"error": board["error"]} if board.get("error") else {
                "findings": [f for f in board.get("board_findings") or [] if f["id"] == "board.set-unreadable"],
                **board_paths(work, board)}}
        print(json.dumps(out, indent=1, default=str))
        return 1 if _summary(states, board, site_line, work)[1] else 0
    text, failed = _summary(states, board, site_line, work, getattr(args, "full", False))
    print(text)
    return 1 if failed else 0


# ---------------------------------------------------------------- mix

def mix_entry(by_id, parts, new_id):
    """A new sets.json entry from named parts ({component: set id}; by_id: {set id: entry}). The base is a copy of
    the entry that gives the first part in registration order; each part brings its component's identity keys and
    entry keys from its set (a key the set lacks is dropped). Its differs_by is empty: the agent writes it in the
    document language (spec 7.10a.3); set.mixed_from records the parts, so every build warns cohesion.mixed. Pure:
    the inputs are not changed."""
    first = next(c for c in components.names() if c in parts)
    base = copy.deepcopy(by_id[parts[first]])
    ident = base.setdefault("identity", {})
    for comp, sid in parts.items():
        spec, src = components.get(comp), by_id[sid]
        for owner, source, keys in ((ident, src.get("identity") or {}, spec.identity_keys),
                                    (base, src, spec.entry_keys)):
            for k in keys:
                if k in source:
                    owner[k] = copy.deepcopy(source[k])
                else:
                    owner.pop(k, None)
    ident["set"] = dict(ident.get("set") or {}, id=new_id, recommended=False,
                        name=f"{(ident.get('set') or {}).get('name', 'Mix')} (mix)", differs_by="",
                        mixed_from=dict(parts))
    return base


def cli_mix(args):
    """New set from named parts: A:logo A:type B:palette --as D. The logo is re-coloured with D's palette.
    sets.json is read and checked whole before anything is written: a draft error is exit 2 with nothing written."""
    identitylib.utf8_console()
    work = os.path.abspath(args.work)
    path = os.path.join(work, "sets.json")
    try:
        draft = draft_sync.read_draft(work)
    except draft_sync.DraftError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    by_id = {}
    for i, e in enumerate(draft["sets"]):
        by_id.setdefault(identitylib.set_id_of(e, i), e)  # a repeated id: the first entry wins, as in sync
    new_id = args.as_id.upper()
    if not (len(new_id) == 1 and "A" <= new_id <= "Z"):
        print(f"error: --as must be one letter A-Z, got {args.as_id!r}", file=sys.stderr)
        return 2
    if new_id in by_id:
        print(f"error: set {new_id} already exists", file=sys.stderr)
        return 2
    parts = {}
    for p in args.parts:
        sid, _, comp = p.partition(":")
        if sid.upper() not in by_id or comp not in components.names("set"):
            print(f"error: {p!r}: use SET:{'|'.join(components.names('set'))} with an existing set",
                  file=sys.stderr)
            return 2
        parts[comp] = sid.upper()
    if len(draft["sets"]) >= identitylib.SETS_MAX:
        print(f"error: {path}: already holds {len(draft['sets'])} sets, the most a draft can hold; remove one "
              f"before mixing", file=sys.stderr)
        return 2
    base = mix_entry(by_id, parts, new_id)
    draft["sets"].append(base)
    _write_json(path, draft)
    workflow.clear_selection(work)
    try:
        states, board, site_line = run_build(work, [new_id], site=False)
    except draft_sync.DraftError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    text, failed = _summary(states, board, site_line, work)
    out = sys.stderr if getattr(args, "json", False) else sys.stdout
    print(text, file=out)
    print(f"warn cohesion.mixed: {mixed_finding(new_id, parts)['message']}", file=out)  # next: names the order
    code = 1 if failed else 0
    if getattr(args, "json", False):
        st = states.get(new_id) or {}
        print(json.dumps({"ok": code == 0, "set": new_id, "parts": parts,
                          "findings": st.get("final") or st.get("findings") or []}, ensure_ascii=False, default=str))
    return code


# ---------------------------------------------------------------- critique

def critique_slug(site):
    """Work-folder name for one critique input: a readable 40-character prefix plus a hash of the whole input,
    so inputs that share a prefix (or have no host) never land in, and wipe, the same folder."""
    from urllib.parse import urlparse
    prefix = re.sub(r"[^a-z0-9]+", "-", (urlparse(site).netloc or site).lower()).strip("-")[:40] or "site"
    return prefix + "-" + hashlib.sha256(site.encode("utf-8")).hexdigest()[:8]


def cli_critique(args):
    """Audit existing assets: fonts, palette, logo SVG, site. Prints findings grouped by component."""
    identitylib.utf8_console()
    langs = [x.strip() for x in (args.langs or "en").split(",") if x.strip()]
    findings = []
    if args.site:
        sp = _optional("site_preview")
        if sp:
            buf = io.StringIO()
            host = critique_slug(args.site)
            crit = os.path.abspath(os.path.join("brand-identity", ".critique", host))
            shutil.rmtree(crit, ignore_errors=True)  # a fresh read per run: no stale logo from an earlier site
            os.makedirs(crit, exist_ok=True)
            try:
                with contextlib.redirect_stdout(buf):
                    sp.cli_site(argparse.Namespace(action="extract", targets=[crit, args.site], sets=None,
                                                   full=False, download_fonts=False))  # nothing uses it here
            except SystemExit as e:
                if e.code == sigterm.EXIT:  # SIGTERM (the CLI's handler): the command stops
                    raise
            if not args.logo and os.path.isfile(os.path.join(crit, "site", "logo.svg")):
                args.logo = os.path.join(crit, "site", "logo.svg")  # audit the site's own mark
            findings.append(finding("site.extract", "site", "info", buf.getvalue().strip()[:400]))
    if args.fonts:
        fa = _optional("font_audit")
        for fam in [x.strip() for x in args.fonts.split(",") if x.strip()]:
            try:
                findings += fa.audit(fam, langs)
            except Exception as e:  # noqa: BLE001
                findings.append(finding("type.audit", "type", "gate", f"{fam}: {e}"))
    if args.palette:
        import palette_audit
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                pal = colorlib.load_palette(args.palette, partial=True)
                audit = palette_audit.audit_palette(pal, grounds=[])
            msg, sev = palette_audit.summary_text(pal, audit).strip(), "info" if audit["passed"] else "gate"
        except colorlib.PaletteError as exc:
            msg, sev = f"error: {exc}", "gate"
        findings.append(finding("palette.audit", "palette", sev, msg[:600]))
    if args.logo:
        import logolib
        with open(args.logo, encoding="utf-8") as fh:
            svg = fh.read()
        for tag in ("<text", "<image", "<filter", "<foreignObject"):
            if tag in svg:
                findings.append(finding("logo.master", "logo", "gate", f"logo file contains {tag}>",
                                        suggested_fix="outline text and remove raster/filters"))
        try:
            logolib.resolve_symbol(svg)
        except Exception as e:  # noqa: BLE001
            findings.append(finding("logo.parse", "logo", "warn", f"could not resolve shapes: {e}"))
    full = getattr(args, "full", False)
    order = {"gate": 0, "warn": 1, "info": 2}
    lines = [f"{f['severity'].upper()} {f['component']} {f['id']}: {f['message']}"[:200]
             for f in sorted(findings, key=lambda f: order[f["severity"]])]
    text = "\n".join(lines) or "no assets given (use --site, --fonts, --palette, --logo)"
    if not full and len(text.encode()) > STDOUT_CAP:
        text = text.encode()[:STDOUT_CAP - 40].decode("utf-8", "ignore").rsplit("\n", 1)[0] + "\n... (--full)"
    code = 1 if any(f["severity"] == "gate" for f in findings) else 0
    if getattr(args, "json", False):
        print(text, file=sys.stderr)
        print(json.dumps({"ok": code == 0, "findings": findings}, ensure_ascii=False, default=str))
    else:
        print(text)
    return code
