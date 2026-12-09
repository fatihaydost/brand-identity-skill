#!/usr/bin/env python3
"""Comparison board for all sets of a brand work folder. docs/architecture.md sections 4.7, 7.2.

Writes to <work>/:
  board.html, board.png  cards side by side (RECOMMENDED framed), with a site each card's applied first screen
                         and header close-up, then the comparison table. For the user.
  review.png             <= 2000 px long edge, 2x2 grid of cards (4th cell: compact table when there are 3 sets),
                         logo rows legible. For the model's one look.
  table.md               set · mechanism · one column per component in new/refresh · where it differs ·
                         risks/flags. keep/none components get no column.
Cards are (re)rendered through identity_card.render when card.png is missing or its inputs hash
(identity_card.inputs_sha) differs from the one identity.json records in `derived`.

Usage:
  python3 scripts/identity_board.py brand-identity/ferrow
"""
import argparse
import json
import os
import shutil
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

if __name__ == "__main__":
    import pydeps  # noqa: E402
    pydeps.ensure()  # missing packages: re-run in uv's cached environment (or the fallback venv)

import components  # noqa: E402
import freshness  # noqa: E402
import identity_card  # noqa: E402
import identitylib  # noqa: E402
import presentlib as pl  # noqa: E402
import render_png  # noqa: E402

e = pl.e
BOARD_PNG = "board.png"  # workflow.BOARD names it too


def _num_word(t, n):
    return t(f"board.n_word.{n}") if 1 <= n <= 4 else t("board.n_word.other", n=n)


def _t(infos):
    return pl.strings(infos[0]) if infos else pl.strings({"identity": {"brand": {}}, "work": None})


def _frame_font():
    try:
        import palette_board
        return palette_board.font_faces()
    except Exception:  # noqa: BLE001 - the frame falls back to system-ui
        return ""


# ----------------------------------------------------------------------------- table

def table_components(infos):
    comps = []
    for c in identitylib.COMPONENTS:
        if any(pl.mode_of(i["identity"], c) in ("new", "refresh") for i in infos):
            comps.append(c)
    return comps


def cell_component(info, comp, t=None):
    """The table cell of a component (its table_cell hook; "" without one)."""
    t = t or pl.strings(info)
    spec = components.get(comp)
    return spec.table_cell(info, t) if spec.table_cell else ""


def cell_logo(info, t):
    lg = info["identity"].get("logo") or {}
    kind = t.word("logo_type", lg.get("type") or "", (lg.get("type") or "").replace("+", " + "))
    return f"{kind}: {lg.get('concept') or ''}".strip(": ")


def cell_type(info, t):
    ty = info["identity"].get("type") or {}
    d, tx = ty.get("display") or {}, ty.get("text") or {}
    dw = "/".join(str(w) for w in d.get("weights") or [])
    tw = "/".join(str(w) for w in tx.get("weights") or [])
    m = ty.get("mono") or {}
    mono = (f" + {t('board.mono')} {m.get('family', '?')} {'/'.join(str(w) for w in m.get('weights') or [])}"
            if m.get("family") else "")
    pm = ty.get("pairing_mode") or ""
    return (f"{d.get('family', '?')} {dw} + {tx.get('family', '?')} {tw}{mono} "
            f"({t.word('pairing', pm, pm.replace('-', ' '))})")


def cell_palette(info, t):
    pal = info["palette"]
    if not pal:
        return t("board.not_built")
    lt = pal["modes"]["light"]
    feels = ", ".join(pal.get("feels") or [])
    hexes = []
    for role in ("primary", "accent"):
        bc = pl.brand_colour(pal, role, lt.get(role))
        if bc:
            hexes.append(f"{bc['name'] + ' ' if bc['name'] else ''}{bc['hex']}")
        elif lt.get(role):
            hexes.append(lt[role])
    return f"{pal.get('name') or ''}: {' + '.join(hexes)}" + (f"; {feels}" if feels else "")


def cell_palette_html(info, t):
    """The palette cell with swatches of primary, accent and text in front (HTML table)."""
    txt = e(cell_palette(info, t))
    if not info["palette"]:
        return txt
    lt = info["palette"]["modes"]["light"]
    sw = "".join(f'<i class="sw" style="background:{lt[k]}"></i>' for k in ("primary", "accent", "text") if lt.get(k))
    return sw + " " + txt


def risks(info, card_findings, t=None):
    t = t or pl.strings(info)
    audit = info["identity"].get("audit") or {}
    fs = pl.shown_findings(info["identity"], card_findings)
    gates = [f for f in fs if f.get("severity") == "gate"]
    warns = [f for f in fs if f.get("severity") == "warn"]
    parts = []
    # finding messages are written for the agent (English); t.finding() localises them for other languages
    if gates:
        parts.append(("gate", f"{t.n('card.gates', len(gates))}: {t.finding(gates[0])}"))
    if warns:
        parts.append(("warn", f"{t.n('card.warnings', len(warns))}: {t.finding(warns[0])}"))
    # AI defaults: only ids the audit matched (audit.defaults.matched). Matched + reason = justified (info);
    # matched without a reason = warn; declared but not matched = not shown.
    matched = ((audit.get("defaults") or {}).get("matched") or []) if isinstance(audit.get("defaults"), dict) else []
    matched = [m if isinstance(m, str) else (m or {}).get("id") for m in matched]
    why = {d.get("id"): d.get("why") for d in info["identity"].get("defaults_used") or [] if d.get("id")}
    for mid in [m for m in matched if m]:
        # a reason may be filed under the flag id or its logo tag (logo-literal-object / literal-object)
        reason = why.get(mid) or why.get(mid.removeprefix("logo-")) or why.get(f"logo-{mid}")
        if reason:
            w = " ".join(str(reason).split())
            w = w if len(w) <= 70 else w[:69].rstrip() + "…"
            parts.append(("info", f"{t('board.ai_justified')}: {mid} — {w}"))
        elif not any(mid in str(f.get("id", "")) or mid in str(f.get("message", "")) for f in warns):
            parts.append(("warn", f"{t('board.ai_no_reason')}: {mid}"))
    if not parts:
        parts.append(("ok", t("board.none_found") if audit else t("board.no_audit")))
    return parts


def _md(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def _head(t, comps):
    return ([t("board.col.set"), t("board.col.mechanism")] + [t(f"board.col.{c}") for c in comps]
            + [t("board.col.differs"), t("board.col.risks")])


def table_md(infos, results, t=None):
    t = t or _t(infos)
    comps = table_components(infos)
    head = _head(t, comps)
    rows = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for info in infos:
        st = info["identity"]["set"]
        name = f"**{st['id']} · {st.get('name') or ''}**" + (f" ({t('card.recommended')})" if st.get("recommended")
                                                              else "")
        cells = [name, st.get("mechanism") or ""] + [cell_component(info, c, t) for c in comps]
        cells += [st.get("differs_by") or "", "; ".join(x for _k, x in risks(info, results[info["dir"]], t))]
        rows.append("| " + " | ".join(_md(c) for c in cells) + " |")
    for comp, fs in pl.kept_notes([i["identity"] for i in infos]).items():
        rows.append("")
        rows.append(t("board.kept_notes_md", comp=t(f"comp.{comp}"), n=len(fs)) + " — " + "; ".join(
            dict.fromkeys(_md(t.finding(f)) for f in fs[:3])))
    return "\n".join(rows) + "\n"


def table_html(infos, results, t=None):
    t = t or _t(infos)
    comps = table_components(infos)
    head = _head(t, comps)
    out = ["<table><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr></thead><tbody>"]
    for info in infos:
        st = info["identity"]["set"]
        tds = [f"<td>{e(st['id'])} · {e(st.get('name') or '')}</td>",
               f'<td style="width:24%">{e(st.get("mechanism") or "")}</td>']
        for c in comps:
            spec = components.get(c)
            txt = spec.table_cell_html(info, t) if spec.table_cell_html else e(cell_component(info, c, t))
            tds.append(f"<td>{txt}</td>")
        tds.append(f"<td>{e(st.get('differs_by') or '')}</td>")
        rk = "<br>".join(f'<span class="{"g" if k == "gate" else ""}">{e(x)}</span>'
                         for k, x in risks(info, results[info["dir"]], t))
        tds.append(f'<td class="risk">{rk}</td>')
        out.append("<tr>" + "".join(tds) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


# ----------------------------------------------------------------------------- board

def _site_shots(work, set_id):
    """The set's applied site from <work>/site/apply.json (`site apply`, live or mock): absolute paths of
    (first screen, header close-up). The first screen is the `desktop` shot (live), else `landing-desktop`, else
    the first `*-desktop` key in sorted order; the header is `header` (live only). The key is chosen before the
    file is looked at: a chosen shot missing on disk is None (no fallback to another shot)."""
    data = freshness.read_cache(os.path.join(work, "site", "apply.json"))
    st = (data.get("sets") or {}).get(set_id) if isinstance(data, dict) and isinstance(data.get("sets"), dict) \
        else None
    shots = st.get("shots") if isinstance(st, dict) else None
    if not isinstance(shots, dict):
        return None, None

    def path(key):
        rel = shots.get(key) if key else None
        if not isinstance(rel, str) or not rel:
            return None
        p = os.path.join(work, rel)
        return p if os.path.isfile(p) else None

    desktop = sorted(k for k in shots if isinstance(k, str) and k.endswith("-desktop"))
    first = next((k for k in ("desktop", "landing-desktop") if k in shots), desktop[0] if desktop else None)
    return path(first), path("header")


def cards_html(infos, results, work, t=None):
    t = t or _t(infos)
    cols = []
    for info in infos:
        st = info["identity"]["set"]
        res = results[info["dir"]]
        failed = identity_card.first_gate(info["identity"], res)
        badge = (f'<span class="rec">{e(t("board.recommended"))}</span>' if st.get("recommended") and not failed else
                 f'<span class="fail">{e(t("card.failed"))}</span>' if failed else "")
        rel = os.path.relpath(os.path.join(info["dir"], "card.png"), work).replace(os.sep, "/")
        site = ""
        first, header = _site_shots(work, st["id"])
        if first or header:
            imgs = ""
            for shot, cap in ((first, "board.site_first"), (header, "board.site_header")):
                if shot:
                    src = os.path.relpath(shot, work).replace(os.sep, "/")
                    imgs += f'<div><img src="{e(src)}" alt=""><div class="cap">{e(t(cap))}</div></div>'
            site = f'<div class="site">{imgs}</div>'
        cls = "col is-rec" if st.get("recommended") and not failed else "col"
        cols.append(f'<div class="{cls}"><div class="hd">{e(st["id"])}<b>{e(st.get("name") or "")}</b>{badge}</div>'
                    f'<img class="shot" src="{e(rel)}" alt="{e(t("board.card_alt", id=st["id"]))}">{site}</div>')
    return "".join(cols)


def lede(infos, t=None):
    t = t or _t(infos)
    rec = next((i for i in infos if i["identity"]["set"].get("recommended")), None)
    if not rec:
        return e(t("board.no_rec"))
    st = rec["identity"]["set"]
    return (f"<b>{e(t('board.rec_line', id=st['id'], name=st.get('name') or ''))}</b> "
            f"{e(st.get('mechanism') or '')}")


def board_warnings(infos, t=None):
    """Board-level warnings already present in the sets' audits (cohesion findings are written by pipeline)."""
    t = t or _t(infos)
    seen, out = set(), []
    for i in infos:
        for f in (i["identity"].get("audit") or {}).get("findings") or []:
            txt = t.finding(f) if f.get("component") == "cohesion" else None
            if txt and txt not in seen:  # dedupe what the reader sees (the sentence carries the sets involved)
                seen.add(txt)
                out.append(txt)
    lines = [f"{e(t('board.cohesion'))}: {e(m)}" for m in out[:4]]
    for comp, fs in pl.kept_notes([i["identity"] for i in infos]).items():
        gates = sum(1 for f in fs if f.get("severity") == "gate")
        first = " ".join(str(t.finding(fs[0])).split())[:110]
        lines.append(e(t.n("board.kept_notes", len(fs), comp=t(f"comp.{comp}")))
                     + (f" ({e(t.n('card.gates', gates))})" if gates else "") + f" — {e(first)}")
    if not lines:
        return ""
    return '<div class="warns">' + "<br>".join(lines) + "</div>"


def review_html(infos, results, work, css, font, t=None):
    t = t or _t(infos)
    cells = []
    for info in infos[:4]:
        st = info["identity"]["set"]
        rel = os.path.relpath(os.path.join(info["dir"], "card.png"), work).replace(os.sep, "/")
        failed = identity_card.first_gate(info["identity"], results[info["dir"]])
        rec = " is-rec" if st.get("recommended") and not failed else ""
        cells.append(f'<div class="cell{rec}"><img src="{e(rel)}" alt=""></div>')  # the card names itself
    if len(cells) < 4:
        rows = []
        for info in infos:
            st = info["identity"]["set"]
            rk = "; ".join(x for k, x in risks(info, results[info["dir"]], t) if k != "info")  # compact for review
            g = any(k == "gate" for k, _x in risks(info, results[info["dir"]], t))
            rows.append(f'<div class="r"><b>{e(st["id"])}</b><div>{e(st.get("name") or "")} — '
                        f'{e(st.get("differs_by") or st.get("mechanism") or "")}<br>'
                        f'<span class="{"g" if g else ""}">{e(rk)}</span></div></div>')
        cells.append(f'<div class="tcell"><h2>{e(t("board.comparison"))}</h2>{"".join(rows)}</div>')
    while len(cells) < 4:
        cells.append('<div class="cell"></div>')
    return pl.fill(pl.read_template("board", "review.html"),
                   {"BRAND": e(infos[0]["identity"]["brand"]["name"]), "FRAME_FONT": font, "CSS": css,
                    "CELLS": "".join(cells), "DOC_LANG": e(t.html_lang), "T_REVIEW": e(t("board.review"))})


def _render_pages(jobs):
    """Draw one-page documents together (render_png.render_many): each job {html, png, width, height, scale} gives the
    first `.page` of html as png. Returns [render's dict with "png", or the job's exception] in job order."""
    out = []
    drawn = render_png.render_many([dict(html=j["html"], out=j["png"] + ".pages", width=j["width"],
                                         height=j["height"], pages=True, probe=True, scale=j["scale"]) for j in jobs])
    for j, r in zip(jobs, drawn):
        if isinstance(r, Exception):
            out.append(r)
            continue
        try:
            if not r.get("pages"):
                raise RuntimeError(f"no page rendered from {j['html']}")
            shutil.move(r["pages"][0], j["png"])
            shutil.rmtree(j["png"] + ".pages", ignore_errors=True)
            identity_card.note_render(j["png"])
            out.append({**r, "png": j["png"]})
        except Exception as exc:  # noqa: BLE001 - this page's error is its own result
            out.append(exc)
    return out


def _board_parts(infos, results, work, t):
    """The board template's values except DATE and YEAR, and the page width."""
    n = len(infos)
    cols = n if n <= 3 else 2
    width = 3344 if cols == 3 else (2300 if cols == 2 else 1400)
    brand = infos[0]["identity"]["brand"]
    nw = _num_word(t, n)
    values = {
        "LANG": e((brand.get("languages") or ["en"])[0]), "BRAND": e(brand["name"]), "FRAME_FONT": _frame_font(),
        "WIDTH": width, "COLS": cols, "CSS": pl.read_template("board", "board.css"), "ARROW": pl.ARROW,
        "DOC_LANG": e(t.html_lang), "T_DOC": e(t("card.doc")), "T_SUB": e(t("board.sub", n_word=nw)),
        "T_PICK": e(t("board.pick")), "T_COMPARISON": e(t("board.comparison")), "T_DRAFT": e(t("card.draft")),
        "VERSION": identity_card.VERSION, "N": n,
        "TITLE": e(t("board.title", n_word=nw, brand=brand["name"])), "LEDE": lede(infos, t),
        "CARDS": cards_html(infos, results, work, t), "TABLE": table_html(infos, results, t),
        "WARNINGS": board_warnings(infos, t),
        "FOOT_MID": e(" · ".join(x for x in (brand["name"], brand.get("sector")) if x)),
    }
    return values, width


def _fill_board(values, d):
    return pl.fill(pl.read_template("board", "board.html"), {**values, "DATE": e(d), "YEAR": d[-4:]})


def board_page(infos, results, work, date_str=None, t=None):
    """The board's HTML (labels in the document language) -> (html, width)."""
    t = t or _t(infos)
    values, width = _board_parts(infos, results, work, t)
    return _fill_board(values, date_str or pl.today(t=t)), width


def inputs_sha(page, review, cards, scale, shots):
    """Hash of everything the board and the review are drawn from: the board's HTML with the date fixed
    (freshness.DATE_SENTINEL), the review's HTML, the inputs hash of each card they show (in board order), the
    bytes of the site shots (None: missing), the tool fingerprint and the scale."""
    return freshness.sha_json({"board": freshness.sha_text(page), "review": freshness.sha_text(review),
                               "cards": cards, "shots": freshness.sha_files(shots),
                               "tool": freshness.tool_fingerprint(), "scale": scale})


def board_cache(work):
    """<work>/.cache/board.json: the inputs hash the board and the review were last drawn from."""
    return os.path.join(work, ".cache", "board.json")


def _board_record(path):
    """<work>/.cache/board.json when it has the shape render writes, else None (stale: the board is redrawn)."""
    data = freshness.read_cache(path)
    if not isinstance(data, dict) or not isinstance(data.get("inputs_sha256"), str):
        return None
    size = data.get("review_size")
    if not isinstance(data.get("board_findings"), list) or not (
            size is None or (isinstance(size, list) and len(size) == 2
                             and all(isinstance(x, int) and not isinstance(x, bool) for x in size))):
        return None
    return data


def render(work_dir, scale=1.5, rerender=False, date_str=None, cards=None, redraw_board=False):
    """Cards (when stale) -> board.html/png, review.png, table.md. Returns paths, per-set card findings and what
    was drawn (`rendered`) or left as it was (`skipped`), as paths relative to the work folder.
    cards: {absolute set dir: {"findings": [...], "inputs_sha256": h}} for cards the caller already settled;
    those are neither hashed nor drawn here. The board and the review are left as they are when
    <work>/.cache/board.json records the inputs hash they were last drawn from and that hash is unchanged.
    rerender draws every card, the board and the review; redraw_board only the board and the review."""
    work = os.path.abspath(work_dir)
    dirs = identitylib.set_dirs(work)
    if not dirs:
        raise FileNotFoundError(f"no sets under {work}/sets (expected sets/A/identity.json, ...)")
    infos, unreadable = [], []
    for d in dirs:
        try:
            infos.append(pl.load_set(d))
        except (ValueError, OSError) as exc:  # IdentityError, bad JSON, unreadable file: left off the board
            unreadable.append(identitylib.finding("board.set-unreadable", "card", "warn",
                                                  f"set {os.path.basename(d)} left off the board: {exc}",
                                                  suggested_fix="fix its identity.json and build again"))
    if not infos:
        raise RuntimeError(f"no readable set under {work}/sets: "
                           + "; ".join(f["message"] for f in unreadable[:2])[:400])
    results, drawn, skipped = {}, {}, []
    given = {os.path.abspath(k): v for k, v in (cards or {}).items()}

    def card(info):
        try:
            r = identity_card.render(info["dir"], date_str=date_str)
        except Exception as exc:  # noqa: BLE001 - one card's crash is that set's gate, not the board's
            results[info["dir"]] = [identitylib.finding("card.render-error", "card", "gate",
                                                        f"{type(exc).__name__}: {exc}",
                                                        suggested_fix="see the message; other sets were built")]
            return
        drawn[info["dir"]] = r
        results[info["dir"]] = r["findings"]

    def rel(p):
        return os.path.relpath(p, work).replace(os.sep, "/")

    for info in infos:
        if info["dir"] in given:
            results[info["dir"]] = given[info["dir"]].get("findings") or []
            continue
        cached = None
        if not rerender:
            try:
                cached = identity_card.fresh_findings(info["dir"], identity_card.inputs_sha(info["dir"]))
            except Exception:  # noqa: BLE001 - cannot hash: draw it (the render reports the problem)
                cached = None
        if cached is None:
            card(info)
        else:
            results[info["dir"]] = cached
            skipped.append(rel(os.path.join(info["dir"], "card.png")))
    t = _t(infos)
    board_html = os.path.join(work, "board.html")
    board_png, review_png = os.path.join(work, BOARD_PNG), os.path.join(work, "review.png")
    table = os.path.join(work, "table.md")
    out = {"board": board_png, "board_html": board_html, "review": review_png, "table": table,
           "cards": {os.path.basename(k): v["png"] for k, v in drawn.items()},
           "card_findings": {os.path.basename(k): v for k, v in results.items()}}
    hashes = [given[info["dir"]].get("inputs_sha256") if info["dir"] in given else identity_card.card_sha(info["dir"])
              for info in infos]
    css, font = pl.read_template("board", "board.css"), _frame_font()
    values, width = _board_parts(infos, results, work, t)  # each page is built once: hashed, then written
    review_page = review_html(infos, results, work, css, font, t)
    try:
        shots = [p for info in infos for p in _site_shots(work, info["identity"]["set"]["id"])]
        h = inputs_sha(_fill_board(values, freshness.DATE_SENTINEL), review_page, hashes, scale, shots)
    except Exception:  # noqa: BLE001 - cannot hash: draw it (the render reports the problem)
        h = None
    cache_path = board_cache(work)
    cached = _board_record(cache_path)
    if (h and not (rerender or redraw_board) and cached and cached["inputs_sha256"] == h
            and all(os.path.isfile(p) for p in (board_png, review_png, table))):
        size = tuple(cached["review_size"]) if cached["review_size"] else None
        return {**out, "board_findings": cached["board_findings"], "review_size": size,
                "rendered": [rel(r["png"]) for r in drawn.values()],
                "skipped": skipped + [rel(board_png), rel(review_png)]}
    try:  # what is drawn below no longer matches the record until both pages are written
        os.remove(cache_path)
    except OSError:
        pass
    with open(board_html, "w", encoding="utf-8") as fh:
        fh.write(_fill_board(values, date_str or pl.today(t=t)))
    review_path = os.path.join(work, ".cache", "review.html")
    os.makedirs(os.path.dirname(review_path), exist_ok=True)
    with open(review_path, "w", encoding="utf-8") as fh:
        # the review page lives in .cache/, so image paths are relative to the work folder via <base>
        fh.write(review_page.replace("<head>", f'<head><base href="{pl._url(work, None).rstrip("/")}/">', 1))
    board, review = _render_pages([  # drawn together; the board's error first, else the review's
        {"html": board_html, "png": board_png, "width": width, "height": 1200, "scale": scale},
        {"html": review_path, "png": review_png, "width": 2000, "height": 1250, "scale": 1.0}])
    for r in (board, review):
        if isinstance(r, Exception):
            raise r
    with open(table, "w", encoding="utf-8") as fh:
        fh.write(table_md(infos, results, t))
    findings = render_png.probe_findings(board, component="card") + t.findings("card") + unreadable
    size = render_png.png_size(review["png"])
    if h:
        freshness.write_if_changed(cache_path, {"inputs_sha256": h, "board_findings": findings,
                                                "review_size": list(size) if size else None})
    return {**out, "board_findings": findings, "review_size": size,
            "rendered": [rel(r["png"]) for r in drawn.values()] + [rel(board["png"]), rel(review["png"])],
            "skipped": skipped}


def main(argv=None):
    identity_card.pl_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work_dir")
    ap.add_argument("--rerender", action="store_true", help="re-render every card even when up to date")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = render(a.work_dir, rerender=a.rerender)
    except (identitylib.IdentityError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(r, indent=1, default=str)[:20000])
        return 0
    for k in ("review", "board", "table"):  # the model reads review.png; board.png is for the user
        print(r[k])
    for sid, fs in r["card_findings"].items():
        g = [f for f in fs if f["severity"] == "gate"]
        print(f"{sid}: {'✔' if not g else '✘ ' + g[0]['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
