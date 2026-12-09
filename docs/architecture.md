# brand-identity — architecture

The contracts and moving parts of the skill: what each script does, the files they share and the rules they enforce.
Section numbers are stable; code comments refer to them (`docs/architecture.md section 4.3`).

## 0. Principles

- **Few rules, real measurement.** A gate exists only where the thing is measurably broken or irreversible (contrast,
  licence, glyph coverage, file validity, a render exists). Design preferences are warnings at most. Every numeric
  threshold not from a primary source is labelled "heuristic, uncalibrated" in code and docs. No overall scores.
- **Token budget is a feature** (§9). Scripts print short summaries; detail goes to files.
- English everywhere. Python ≥ 3.10 on Linux, macOS and Windows plus a Chromium-based browser; no Node. Python
  packages come through uv when it is installed (§4.0).
- **Only `pipeline.py`/`brand.py` write `identity.json`** (through `identitylib.save_identity`); modules return values.

## 1. What the skill does

Logo + typography + colour palette as **coherent identity sets**, compared side by side, then a guideline kit for the
chosen one.

| Mode | Trigger | Output |
|---|---|---|
| **Create** | new brand, or any subset of logo / type / palette wanted | N sets → cards + comparison table (+ site preview) → user picks → kit |
| **Critique** | "what do you think of our identity / logo / fonts / colours", URL or files | gates + short findings per component + top-3 measurable fixes |

Refresh is Create with a component in `refresh` state.

### 1.1 Intake (one message, only unresolved blocking questions)

Per component — **logo, type, palette** — one of `new` · `refresh` (user has one, evolve it) · `keep` (use as-is) ·
`none` (not needed). `none` + an existing asset → shown and used as a constraint; `none` + nothing → its block
collapses. Plus number of sets (default **3**, 1–4; 4 is outside the budget), site URL or files, brand languages, and
whether the product shows numbers (tabular figures). With a site, read it first (`brand.py site extract`) and only ask
what is still missing. Sector, audience, 3 attributes and competitors are asked only if the site/files do not answer.

### 1.2 Sets

- Each set has one **mechanism** (one sentence: the single visual idea that yields the mark, the type choice and the
  palette together) and one **expression move** (the one loud thing).
- 2–4 **decision axes** per brief from `references/cohesion.md` (warm–cool, classic–contemporary, playful–serious,
  premium–accessible, quiet–loud, friend–authority), scored −2..+2.
- Sets should differ on ≥ 2 axes and a set's components should sit at the same position — **warnings**, uncalibrated.
- At least one set passes the **reflex test** (§6.3) — a board-level warning if none does. One set is RECOMMENDED.
- `keep` components are fixed constraints; new parts are made to fit them. A conflict is reported as a suggestion; the
  kept component is never changed (gate: its file sha256 is unchanged after every build).
- Mixing on request (`brand.py mix`): new set D from named parts; D's logo is re-coloured to D's palette; cohesion
  warning shown.

### 1.3 Build order inside a set

mechanism → type (display + text) → logo master in one colour (wordmark outlined from the display face; symbol from
primitives) → palette → logo colour versions → card.

### 1.4 Checkpoint, then kit

Board + table (+ site preview). **Stop and wait for the user's pick.** Then the kit (§7.3). Never self-approve.

## 2. Repository layout (repo root = plugin root = marketplace root)

```
.claude-plugin/{plugin.json, marketplace.json}  .codex-plugin/plugin.json  .agents/plugins/marketplace.json  .antigravity-plugin/plugin.json  .cursor-plugin/plugin.json  gemini-extension.json   # name "brand-identity", one version (smoke test)
.claude/ (.gitkeep, eval guard)   .github/workflows/{ci.yml, nightly.yml}
README.md  LICENSE  THIRD_PARTY_NOTICES.md  TRADEMARKS.md  requirements.txt  requirements-dev.txt  requirements-ci.lock
docs/{architecture.md, testing.md}
tools/{smoke_test.py, package_skill.py, skillmeta.py, build_font_catalog.py, export_languages.py, measure_run.py,
               ai_defaults_experiment.py, check_eval_cases.py, e2e_user_flow.py, bench_build.py, capture_site_golden.py,
               hard_path.py, reference_caps.json (§8)}
tests/   tests/fixtures/fonts/{Arvo-Regular.ttf (static, lacks Turkish), Outfit[wght].ttf (variable), OFL-*.txt}
skills/brand-identity/
  SKILL.md (≤ 8 KB)   references/*.md (§8)   scripts/ (§4)   agents/openai.yaml
    scripts/draft_sync.py   sets.json + brief.json → one merged, checked record per set (§3.4, §4.2 step 1)
    scripts/components.py   the component registry: logo, type, palette and their hooks (§4.8)
    scripts/targets.py      the target registry: the kit's outputs and the paths each one owns (§4.8, §7.3)
    scripts/browserlib.py   the one browser layer: candidate list, start-up, the site and render profiles, the
                            render session, the DevTools protocol client (§4.6, §4.7); never imports render_png
    scripts/render_png.py   the measured render path (render, render_many, screenshot_html, screenshot_many) and
                            its CLI (`--which`), on browserlib's render session (§4.7)
    scripts/sigterm.py      SIGTERM → exit 143 for the four CLI entries, so the session closes in `finally`
  templates/{identity.example.json, palette.example.json, sets.example.json, card/, board/, kit/, mock-sites/}
  assets/{fonts/catalog.json, fonts/gf-latin-core.txt, languages.json.gz, ai-defaults.json, library/ (website palettes),
          i18n/{en.json (canonical tool text), tr.json} (§3.6)}
  evals/ (skill-creator case folders and trigger-evals.json; left out of the zip)
dist/ (packager output, ignored)
```
Network tests are opt-in (`BI_NETWORK_TESTS=1`); CI installs `requirements-ci.lock` (the locked `requirements-dev.txt`:
requirements.txt + gflanguages) and the weekly watch (`nightly.yml`) the newest `requirements-dev.txt` (`docs/testing.md`, CI).

## 3. Contracts

### 3.1 Work folder and files

```
<cwd>/brand-identity/<brand-slug>/
  brief.json            # intake answers (schema below)
  sets.json             # the model's ONE draft file for all sets (§3.4); synced into sets/X/ by logos/build
  site/                 # extract.json, competitors.json, screenshots
  sets/X/ identity.json  palette.json  logo/symbol.svg  logo/symbol-small.svg (optional)  logo/build/*
          type/fonts.json (resolved files + locations)  type/specimen.png  card.html  card.png
  board.html  board.png (user-facing)  review.png (≤ 2000 px long edge, for the model)  table.md
  kit/<SET>/  .cache/ (font instances, intermediate renders; never shipped to the user as fonts)
```

`brief.json` (`brand-identity/brief@1`):
```jsonc
{ "schema": "brand-identity/brief@1", "brand": "Moonvault", "tagline": "", "site": null,
  "languages": ["en", "tr"],            // BCP-47-ish; mapped to gflanguages ids (tr -> tr_Latn) by typelib
  "doc_lang": "tr",                     // language of the tool text on cards, board, kit (§3.6); default languages[0]
  "numbers": true,                      // product shows figures -> tnum check
  "components": { "logo": "new", "type": "new", "palette": "keep" },
  "sources": { "palette": "site/extract.json" },   // for keep/refresh/none-with-asset
  "sets": 3, "sector": "", "audience": "", "attributes": [], "competitors": [], "axes": ["warm_cool", "quiet_loud"] }
```
Component state's authority is `brief.json`: every sync (`logos`, `build`) applies each component's mode and source
from the brief to every set's identity, so a mode or source edited by hand in brief.json counts in the next build (an
edit of `components` in identity.json is overwritten). `init --force` does the same work up front: it merges the brief
(unnamed components keep their previous state and source), rewrites every existing set's component mode and source to
match, and prints one `set X: ...` line per change. `brief.json` is validated (`identitylib.brief_problems`): a file
that is not JSON or breaks the contract is a gate on every set (§3.7), not a traceback.

### 3.2 `identity.json` (`brand-identity/identity@1`) — per set, written only by pipeline/brand.py

```jsonc
{
  "schema": "brand-identity/identity@1",
  "brand": { "name": "Moonvault", "tagline": "…", "languages": ["en", "tr"], "doc_lang": "en", "sector": "…",
             "numbers": true },                     // doc_lang optional (§3.6); missing = languages[0]
  "set": { "id": "A", "name": "Night Ledger", "recommended": true, "mechanism": "…", "expression_move": "…",
           "differs_by": "…" },
  "axes": { "warm_cool": 1, "classic_contemporary": 1, "quiet_loud": -1 },          // −2..+2
  "components": { "logo":    { "mode": "new|refresh|keep|none", "status": "proposed|fixed|not_applicable",
                               "source": null, "sha256": null },
                  "type": { … }, "palette": { … } },
  "type": {
    "pairing_mode": "single-family|superfamily|contrast|same-designer|data-face",
    "display": { "family": "Fraunces", "source": "google|fontshare|commercial|user", "license": "OFL-1.1",
                 "weights": [600],
                 "location": { "wght": 600, "opsz": 144, "SOFT": 0, "WONK": 0 },   // EVERY fvar axis pinned
                 "features": [], "case": "as-is|upper|lower", "tracking": -10,     // tracking: 1/1000 em
                 "fallback": "Georgia, serif", "file": null },                    // file: user-supplied font path
    "text": { …, "location": { "wght": 400, "opsz": 14 } },
    "mono": null
  },
  "logo": {
    "type": "wordmark|symbol+wordmark|symbol|monogram",       // emblem is out of v1
    "concept": "…",
    "symbol": "logo/symbol.svg",                               // null for wordmark
    "wordmark": { "text": "Moonvault", "role": "display", "location": null, "tracking": -10, "case": "as-is" },
    "monogram": null,                                          // { "letters": "MV", "role": "display" }
    "lockups": ["horizontal", "stacked"],
    "colors": { "symbol": "primary", "wordmark": "text" },    // palette role key or brand id; resolved per surface mode
    "tags": ["literal-object", "hidden-letter"],              // vocabulary owned by assets/ai-defaults.json
    "clear_space": { "unit": "cap-height|symbol-half|x-height", "multiple": 1, "inferred": true },
    "min_size": { "px": 24, "mm": 8 },
    "misuse": [ { "do": "stretch" }, { "do": "crowd" }, { "do": "recolour" },        // optional, 4–6 items (§7.3)
                { "svg": "logo/misuse-1.svg", "label": "Don't fill the stencil gaps" } ]
  },
  "palette": "palette.json",
  "palette_build": { "strategy": null, "accent": null, "light_bg": null, "dark_bg": null,
                     "neutral_tint": null, "neutral_chroma": null, "extra": [] },   // passed to palette_build.py
  "defaults_used": [ { "id": "fraunces-display", "why": "brief-grounded reason" } ],
  "rationale": [ { "claim": "…", "evidence": "strong|limited|practice", "source": "…" } ],
  "derived": [ { "file": "card.png", "requires": ["logo", "type", "palette"], "inputs_sha256": "…" } ],
  "audit": { "schema": "brand-identity/audit@1", "passed": true, "counts": { "gate": 0, "warn": 2, "info": 1 },
             "findings": [] }
}
```

- Freshness is by content, never by file time (`freshness.py`). `inputs_sha256` = sha256 of the card's HTML with the
  date pinned (`freshness.DATE_SENTINEL`; logos inline, labels, set count) + the bytes of the local files it points at
  (font faces, a raster logo) + the tool fingerprint (path and bytes of every file under `scripts/`, `templates/`,
  `assets/i18n/`, `assets/fonts/`, `assets/ai-defaults.json` and `assets/languages.json.gz`, plus the installed
  fontTools, uharfbuzz and skia-pathops versions (`missing` when absent; computed once per process), so an upgrade,
  even one that only refreshes the bundled language or font data or a dependency, redraws what it could change) + size
  and probe. The date never enters a hash: a new day alone redraws nothing. The hashes are kept with their outputs and
  readable as JSON: the card in `.cache/cards/<SET>.json`, the board and review in `.cache/board.json`, the set build
  in `.cache/build/<SET>.json` (sets.json entry, brief, identity.json without `audit`/`derived`, the bytes of
  palette.json, `type/fonts.json` and its font files, each role's own `type.<role>.file` with the font and licence
  files beside it, the non-PNG files under `logo/`, component sources, `site/logo.svg`, `site/competitors.json`, tool
  fingerprint), the kit in `kit/<SET>/.manifest.json` (§7.3). An output whose hash is unchanged is skipped; an input
  that cannot be read counts as stale. Palette change → logo re-coloured, not re-drawn; type change → wordmark and
  lockups rebuilt, symbol kept.
- A build with nothing changed writes nothing (no file in the work folder changes). This holds for builds without
  `brief.site`: a site build re-runs `site apply`, which rewrites `site/apply.json` and the shot PNGs, so the board
  is redrawn once.
- A user-supplied font file edited in place makes its set stale (the set hash reads each role's own file). Clearing
  the font cache (`${XDG_CACHE_HOME:-~/.cache}/brand-identity/`) makes the next build a full build.
- To force: build with `build --force`, or delete `<work>/.cache`; kit with deleting `kit/<SET>/.manifest.json`
  (`kit` has no `--force`, and `.cache` holds no kit hash).
- `wordmark.location` null = the display face's location with `wght` from `type.display.weights[0]`.
- The identity is rebuilt from the draft on every sync: identity.json keeps only the pipeline's five keys (`schema`,
  `brand`, `components`, `derived`, `audit`); every other key comes from the set's `sets.json` entry, so a key deleted
  from sets.json leaves the identity in the same build.
- Evidence values (`rationale[].evidence` here and in palette.json) are one list, `colorlib.EVIDENCE`
  (`identitylib.EVIDENCE` is the same object).

### 3.3 `palette.json`

`brand-identity/palette@1` (`templates/palette.example.json` is a full example). For a `new`/`refresh` palette the
model writes a **partial** palette (`brand[]` seeds, `name`, `direction`, optional `feels`); the pipeline runs
`palette_build.py --from palette.json` with `identity.palette_build` options; "built" = `scales` and both `modes`
present. `refresh` seeds from `components.palette.source` (a palette.json or `site/extract.json` roles). `keep` reads
the source as-is (built by `palette_build` only if it lacks modes, written to the set folder, source untouched).

### 3.4 `sets.json` — the model's single draft (`brand-identity/sets@1`)

One file the model writes in one turn (and edits in parallel calls), holding every set's identity fields, its partial
palette, and its symbol SVG inline:
```jsonc
{ "schema": "brand-identity/sets@1",
  "sets": [ { "identity": { /* identity.json fields without schema/brand/components/derived/audit */ },
              "palette": { /* partial palette@1 */ },
              "symbol_svg": "<svg viewBox=\"0 0 100 100\">…</svg>", "symbol_small_svg": null } ] }
```
An entry may also carry `misuse_svgs: {"misuse-1": "<svg…>"}`, written to `logo/misuse-1.svg` (§7.3).
`logos` and `build` sync it into `sets/X/` (identity.json merged with brief data, palette.json, logo/symbol.svg) before
running; the set folders are the build's truth, `sets.json` is the authoring surface. `templates/sets.example.json`
is complete and valid. A set's id (`identity.set.id`, else the letter of its position) names its folder: an explicit
id that is not one capital letter A-Z stops `logos`, `build` and `mix` before anything is written (exit 2, the entry's
path in the message); two entries with the same valid id are a gate on the first one, and a set whose sync record
carries a draft error is built and gated, never taken from its build record.

### 3.5 Findings and audits (one shape everywhere)

`finding = {id, component: logo|type|palette|cohesion|card|kit|site, severity: gate|warn|info, measured, threshold,
message, suggested_fix, roles?: [...]}`. `identity.audit` as in §3.2. palette.json keeps its own full audit object;
its findings are copied into `identity.audit.findings` with `component: "palette"`.

### 3.6 Tool text language (`i18nlib.py`, `assets/i18n/`)

Two languages, kept apart. `brand.languages` = what the brand writes in (font coverage gate, specimen sentences,
mock copy, brand lines on cards); unchanged by the document language. `brand.doc_lang` = the language of every
label, heading, caption and table header the scripts put on a user-facing output: card, board, `review.png`,
`table.md`, kit pages, `fonts.md`, `tokens/swatches.html`, the logo contact sheet, the board's site-preview
captions. Set by `init --doc-lang` (default: the first of `--langs`); an identity.json without it uses
`languages[0]`. **brief.json is the authority:** `build` copies `brief.doc_lang` into every identity.json, so change
it in brief.json (an edit in identity.json is overwritten by the next build).

- One catalogue: `assets/i18n/en.json` (canonical, flat `key -> text`, `{placeholder}`s; plurals as `<key>.one` /
  `<key>.other`) and full translations (`tr.json`). Code never hard-codes user-visible text; an unknown key raises.
- Lookup for doc_lang L: `<work>/i18n.json` (the agent's translation of en.json, used when its `_lang` is absent or
  L) → `assets/i18n/L.json` → `en.json` per key. Every fallback is reported: one `i18n.missing` warn (component
  `card` from build, `kit` from kit) naming the keys, or saying no translation exists, with the fix (translate
  en.json to `<work>/i18n.json`). No translation at all → English text and English casing.
- `lang`: the root element of each output carries doc_lang (or `en` when nothing is translated), so CSS
  `text-transform` cases the labels by their own language (Turkish i → İ only on Turkish text); brand text (brand
  name, display line, specimen sentences, mock site and header) keeps `lang` = its brand language.
- Findings: messages are English and written for the agent (CLI, audit). A non-English document never shows
  them: `Strings.finding()` gives `finding.<id>` from the catalogue (longest id prefix, or the id without its
  component prefix), else `finding.generic.<severity>` naming the id ("Unresolved blocking issue: <id>"). This
  holds for gates and warnings on the card, board, review, table.md and the contact sheet.
- Numbers in labels follow doc_lang's decimal mark (contrast ratios "14,2:1" in Turkish).
- Mock fallback copy (menu, call to action when brand.copy has none) is brand text: in the brand's first language
  (its shipped catalogue, else English), under that language's `lang`.
- Not translated: CLI stdout/stderr, font style names (Regular, Bold), units and codes (HEX, OKLCH, px). Free text
  the model writes (set names, mechanism, concept, rationale, misuse labels, palette names, sector) is written in
  doc_lang by the model (SKILL.md).
- Test: a pseudo-locale (`tests/test_i18n.py`, every value wrapped in ⟦…⟧ through `<work>/i18n.json`) renders card,
  board, review, table.md, kit, fonts.md, swatches and contact sheet; any visible Latin word outside the markers,
  brand data or the exempt classes (hex, numbers, units, font names) fails.

### 3.7 Contract errors and versions

- Every contract problem is reported in one run: `identitylib.identity_problems`, `brief_problems` and
  `sets_problems` list every violation in document order (a failed structural check skips only the checks that
  depend on it), and `IdentityError` names the file with each problem on its own line.
- In a build, each identity problem is its own `identity.contract` gate; a problem already among the findings is not
  added twice. `identity.sync` gates carry only the draft (`sets.json`) and brief-file errors and a component sync
  hook that raised; palette problems stay with the palette.
- `identitylib.upcast(kind, data)` brings an older schema up to the current one at the read boundary (draft_sync,
  `load_identity`), in memory, step by step through `identitylib.UPCASTS`; the file on disk is rewritten only when a
  build writes it anyway. Scope: the formats published since v1.0.0 (all `@1`, so `UPCASTS` is empty in v1.2). A
  pre-release `brand-color/*` file and a newer `brand-identity` schema get a clear error naming what to do.
- The palette contract (`colorlib`, `palette_build`) still stops at its first error.

## 4. Scripts

### 4.0 Conventions and dependencies

- `requirements.txt`: `fonttools[woff]`, `uharfbuzz`, `skia-pathops`. No `glyphsets`; the language data is bundled
  (`assets/languages.json.gz`, exported from gflanguages by `tools/export_languages.py`; gflanguages is in
  `requirements-dev.txt` only, and `tests/test_languages_data.py` checks the export field by field against it).
- `pydeps.ensure()` at the top of the entry scripts (brand.py, logo_audit, identity_card, identity_board, kit_build):
  when a package is missing and uv is found it re-runs the same command through `uv run --no-project
  --with-requirements requirements.txt` (cached, isolated, never installed into the user's Python; a first `uv run`
  probes the imports, isolated (`python -I`, so the current folder is not on the import path), and an offline
  failure there is reported, not fatal); else it uses the venv at `${XDG_CACHE_HOME:-~/.cache}/brand-identity/venv`
  when present. `BRAND_IDENTITY_ENV` marks the re-run (no second hop). uv is never installed by the scripts.
  `brand.py check` lists what is missing and prints the address of uv's installation page and a pip-in-a-venv line
  (PEP 668 safe); no silent fallbacks.
- Every command: `--help` with examples; stdout ≤ 1.2 KB by default (`--full`, `--json`); diagnostics → stderr;
  non-zero exit on failure; UTF-8 console fix.
- Network only for fonts (Google Fonts CSS/files, GitHub raw google/fonts) and site work; cache under
  `${XDG_CACHE_HOME:-~/.cache}/brand-identity/` plus the work folder's `.cache/`.
- `render_png.screenshot_html(...)` is the stable low-level screenshot call; `render_png.render(...)` adds the probe.

### 4.1 `brand.py` — the one entry point

Handlers: `font_audit.cli_fonts`, `logo_audit.cli_logos`, `site_preview.cli_site`, `kit_build.cli_kit`,
`pipeline.cli_build|cli_mix|cli_critique`, `precheck.cli_validate|cli_schema`, `workflow.cli_next`; each takes the
argparse namespace, returns an exit code. `init`, `next`, `schema`, `validate` and `fonts search` need no Python
package and never hop to uv (`pydeps.needs_packages`); the others hop once, then a marker keyed on the requirements
file skips the probe.

| Command | Does | Prints | `--json` (stdout) | `next:` names |
|---|---|---|---|---|
| `check` | Python packages (and the uv environment in use), browser (started for real, §4.7) | ok / install lines | `ok` + checks | `init NAME --sets 3 --langs …` |
| `init NAME [--site URL] [--sets 3] [--langs en,tr] [--doc-lang tr] [--numbers] [--state logo=keep …] [--source type=PATH …] [--force]` | work folder, brief.json, sets.json skeleton, set folders; `--force` merges the brief (unnamed components keep their previous state and source) and rewrites every existing set's component mode/source to match | paths (+ one `set X: ...` line per change on `--force`) | `ok` + paths | the folder's step (below) |
| `schema [sets\|identity\|brief]` | a short field guide and a minimal example (`templates/schema-guide.json`) | field lines | the guide | `validate WORK` |
| `validate WORK` | every draft, brief, palette and font-name problem at once, without a browser (`precheck.py`); mirrors build's gates; warns on set text that addresses the reader or names another set | one line per problem, counts | `ok`, `counts`, `problems` | the folder's step |
| `site extract WORK URL` / `site competitors WORK URL…` / `site apply WORK [URL\|mock]` | colours, fonts, logo, signals; `extract` saves one of the site's web font files (the body face's, else the heading's) as `WORK/source/fonts/site-body.<ext>` or `site-heading.<ext>` and prints the `init` flags that take it as a refresh source; page text goes under `untrusted_text` and only onto prefixed `site text` lines; `apply` re-applies to the site and re-renders the board (`URL WORK` still works for `extract` and `apply`) | ≤ 15 lines | `ok` + result (+ `proposal` for `extract`) | the folder's step |
| `fonts search [WORDS] [--class a,b] [--mood …] [--exclude-defaults]` | catalogue query; several classes give one block per class | ≤ 12 rows (6 per class) | `count`, `notes`, `families` (or `classes`) | `write the chosen families in sets.json` |
| `fonts audit FAMILY… [--langs …] [--numbers]` | §4.3 checks on one or more families or font files in one run; with several, a missing family is a FAIL line and the others are still audited (exit 1 only if none passes) | finding lines; one summary line per family when several | an audit (`passed`, `counts`, `facts`, `findings`); several: `families`, `passed` | `write the chosen families in sets.json` |
| `logos WORK [--sets A,B]` | sync sets.json → fonts → wordmarks → symbols → lockups → one-colour checks → **one contact sheet** | sheet path + gate lines | `ok` + result | the folder's step |
| `build WORK [--sets …] [--force]` | §4.2; calls `site apply` itself when brief.site is set | ≤ 1.2 KB table + failures + board path (relative and absolute; a warning when the work folder is in a temporary folder) | per set + `_build` (no `ok`) | the folder's step |
| `mix WORK A:logo A:type B:palette --as D` | §1.2; writes D's draft only when the mix succeeds | like build | `ok` + result | the folder's step |
| `kit WORK X` / `kit WORK/sets/X` (`--set X`) `[--full] [--only a,b \| --skip a,b]` | §7.3; records the pick in `WORK/selection.json` (`brand-identity/selection@1`); warns on set text that addresses the reader or names another set; `--only`/`--skip` rebuild the named kit targets (§4.8) | pages + PDF path + gates | the kit result | the folder's step |
| `critique [--site URL] [--logo f.svg] [--fonts …] [--palette p.json] [--langs …]` | audits on existing assets | findings summary | `ok` + findings | none |
| `next WORK` | the folder's step, read without running anything | the `next:` line | `command`, `read`, `stop`, `why` | (is the line) |

Every command takes `--help` (with examples) and `--json`, and exits non-zero on failure. With `--json`, stdout is
exactly one JSON object; a failing command that printed nothing there prints `{"ok": false, "error": "<message>"}`.
`ok` is in the shapes that have it (check, init, logos, mix, site, critique, validate) and matches the exit code.

**`next:` line.** Every command but `critique` and `next` ends with one line `next: brand.py CMD · read: a.md ·
why`, `next: STOP · why` or `next: <what to do>` (at most 240 bytes, but the command is never cut: only the reason
is; the WORK path is shell-quoted, so the command can be copied as printed). It goes to stdout, or to stderr with `--json`, and is printed after an error exit too.
Commands without a work folder print a fixed row (table above). In a work folder `workflow.next_step` takes the
first row that holds: no brief → `init`; no draft → `schema sets` with the reference cards to read; gates in the draft
→ `validate WORK`; a set `mix` made (`identity.set.mixed_from`) with an empty `differs_by` → `build WORK --sets D`
(write D's `differs_by` first); logo sheet older than the draft (logo new or refresh) and a set whose mark (a hash of
its logo and type keys) is not in `.cache/logo-sheet.json`, which `logos` writes → `logos WORK`; board older than
the draft or the brief, or a set never built → `build WORK`; gates in a set's audit → `build WORK --sets A,C`; no pick
→ STOP (show the board and wait); kit older than its set → `kit WORK X` with `kit.md`; a kit whose manifest says
`passed: false` → `kit WORK X` (fix the kit gates: their ids); else STOP (the kit's folder).
Freshness is file mtimes: `build` touches the board record and `kit` its manifest even when they skipped the work,
so a draft saved without a change does not keep `next` on the same step. `next WORK` prints the same line on its
own.

### 4.2 `build` pipeline (`pipeline.py`, per set; a failure is isolated: one component's crash is that set's `<comp>.error` gate, a set whose build raises gets `build.error`, a card that cannot be drawn gets `card.render-error`; the other sets and components continue)

1. `draft_sync.sync`: sets.json + brief.json merged into each set's identity in memory, the components' sync hooks
   run (the logo's writes the drafted drawings), then identity.json + palette.json validated; check `keep` sources'
   sha256. **The brief has full authority over the mode and source of every component it names**
   (`draft_sync.component_states`, the one place of the rule): without `sources.<c>` the identity's old source is
   dropped, except for a logo in `keep|refresh|none` with no source when `WORK/site/logo.svg` exists, which becomes
   its source; a brief that does not name the component (a v1.0 folder) leaves the old entry, and there too a logo
   in `keep|refresh|none` without a source takes `WORK/site/logo.svg` when it exists.
2. the components' build hooks in their `build` rank order from the registry (§4.8): palette, type, logo.
   - palette: build if not built (§3.3) → palette audit (`--context identity`); both run in process
     (`palette_build.build_from_options`, `palette_audit.audit_file`), no child Python.
   - fonts: `resolve_font` for every role at its pinned location → font audit.
   - logo: wordmark / monogram outlines → symbol boolean resolve → lockups → colour versions → logo audit.
3. defaults: match against `assets/ai-defaults.json` (fonts, OKLCH regions, `logo.tags`) → flags without a
   `defaults_used[].why` are warnings shown on the card and in the table.
4. render the card through `render_png.render` with the probe (§4.7) → card gates (fonts loaded, overflow, text
   contrast, logo px).
5. write `identity.audit` and `derived[]`.
A set whose inputs hash matches `.cache/build/<SET>.json` is not built again; its card is drawn only when its own
hash changed (once per build).
After all sets: cohesion warnings (axis distance between sets, default-free set exists), then the board, `review.png`
and table once, skipped when `.cache/board.json` records the same hash.
`build --force` builds every set and draws every card, the board and the review (deleting `<work>/.cache` does the
same); with `--sets` it builds and draws only the sets given, then the board and the review, and leaves the other
sets' cards as they are. `build --json`: per set id `findings`, `defaults`, `built`; build-level fields under `_build`:
`rendered` (PNG paths drawn in this run, relative to the work folder), `skipped` (outputs left as they were), `board`
(error or `board.set-unreadable` findings); exit 1 on any gate.
A set that failed a gate still gets a card, marked FAILED with its first gate message.
stdout: one row per set (name · mechanism · gates ✔/✘ · warnings · flags), then failures, then paths.

### 4.3 Type: `typelib.py`, `font_audit.py`, `tools/build_font_catalog.py`

- **Catalogue** `assets/fonts/catalog.json`, built offline from google/fonts METADATA.pb (family, category, designer,
  axes with ranges and defaults, subsets, licence), the fonts.google.com metadata endpoint for popularity (build time
  only; the build tolerates its absence) and our own fontTools measurements (x/cap ratio, stroke contrast, width,
  weights, `tnum`, `locl`, base-exemplar coverage per language, I/l/1 raster similarity, woff2 size estimate).
  Ship only computed fields and factual metadata; Google's `tags/*.csv` scores are fetched at runtime into the cache
  (licence unconfirmed), never committed. Fontshare entries: `license: "ITF-FFL-2.0"`, `render: false`.
  `ai_default` flag from `ai-defaults.json`.
- **`resolve_font(family, location=None, source=None, file=None) -> Path`**: downloads/caches the family, returns a
  **static instance** with every fvar axis pinned (`fontTools.varLib.instancer`, overlaps removed on non-CJK glyphs;
  CJK-block glyphs keep their overlaps flagged `OVERLAP_SIMPLE`). Instances live only in caches: they are OFL Modified
  Versions and are never written to user outputs as font files. `font_info(path) -> dict` (names, metrics, axes,
  features, cmap size).
- **Coverage:** for each brief language, map to a gflanguages id via its default script (`tr` → `tr_Latn`; data from
  the bundled `assets/languages.json.gz`); **gate**:
  100% of the precomposed **base** exemplars (combining-mark entries skipped); auxiliary + punctuation: warn;
  GF Latin Core (vendored `assets/fonts/gf-latin-core.txt`, Apache-2.0, notice line): info. Non-Latin languages:
  the same rule on their base exemplars; if the catalogue has no family covering them, say so.
- **Other checks:** licence known and covers the use (logo outline, web, app, PDF embed; commercial/FFL → note) — gate;
  `tnum` when `brand.numbers` — gate; text family with < 2 usable weights (a wght axis spanning 400–700 counts) — warn;
  I/l/1 similarity IoU > 0.9 — warn (suggest `ss`/`cv`), heuristic; high stroke contrast in the text role — warn;
  total web weight — info.
- **Rendering policy:** Google Fonts (OFL/Apache/UFL) rendered and outlined; Fontshare link + note only; commercial →
  name + licence note + a rendered free alternative; user files used as given, never redistributed. No subsetting in
  outputs. Locale-aware casing for `case: upper|lower` using the first brief language (Turkish i → İ) and the HarfBuzz
  buffer language set so `locl` applies; CSS uses the same `lang`.

### 4.4 Logo: `logolib.py`, `logo_audit.py`  (craft notes: `references/logo.md`)

- `wordmark_svg(text, font_path, location, features, tracking, case, lang) -> str`: HarfBuzz shaping (kerning on,
  ligatures off unless listed in features) → outlines → overlaps removed (pathops) → one `<g id="wordmark">` with
  `data-cap-height`, `data-baseline`, `data-advance` in viewBox units where cap height = 100.
- `text_path(text, font_path, location, features, lang) -> str`: same outlining for monogram letters.
- `resolve_symbol(svg_text) -> str`: model-authored symbol on a 100-unit grid from primitives; `data-op=
  "union|subtract|intersect"` resolved with skia-pathops; strokes outlined; viewBox normalised; one-colour groups by
  `data-color` (palette role).
- `lockup(symbol_svg, wordmark_svg, kind) -> str`: horizontal/stacked from cap height units; optical alignment to cap
  height, not the box.
- `variants(identity, palette, out_dir) -> dict`: full colour, one-colour dark, one-colour light, on each palette surface,
  symbol only, favicon 16/32/48 (uses `symbol-small.svg` when present), app icon 512 with safe area; SVG + PNG.
  Roles resolve in the mode of the surface they sit on; coloured role grounds try full colour (in the brand's locked
  hexes) first and fall back to one colour if the largest painted part of either the symbol or the wordmark is below
  3:1 (unless a tile/outline device carries the symbol).
- `logo_audit.audit(identity, palette, build_dir) -> list[finding]`. Gates: master has no `<text>/<image>/filter/
  foreignObject` and has a viewBox; colours only from palette roles; 16 and 32 px renders exist; every coloured part
  ≥ 3:1 against each surface it is placed on, or a tile/outline device declared (largest painted part (`data-area`) is
  the main check, the others warn). Warns (heuristic, uncalibrated): more than 3 colours without a reason; smallest
  feature narrower than 1 px at 16 px (raster erosion test); false holes (non-zero vs even-odd raster difference);
  wordmark font licence missing.
- `cli_logos`: sync, build all sets, render **one contact sheet** (each set: primary large, 32 and 16 px, one-colour on
  light and dark) ≤ 1600 px long edge.

### 4.5 Colour

`colorlib.py`, `palette_build.py`, `palette_audit.py`, `export_tokens.py`, library tools. Default stdout trimmed to the summary contract (`--full` restores tables); `palette_audit --context identity` skips the
checks the identity audit owns (card-level text contrast).

### 4.6 Site: `site_palette.py`, `site/site_engine.js`, `browserlib.py`, `site_preview.py`

`apply --identity sets/X/identity.json`: colours as today, plus fonts served to the page as `FontFace`s from the
font bytes, `font-family` rewritten for the heading/body roles found by `extract` (stylesheets are rewritten in
flight, `<style>` rules and inline styles in the page), `size-adjust` set from the x-height ratio of new vs old face
(measured in-page), `font-optical-sizing: none` with the role's `font-variation-settings`; header logo replaced
(img/svg/text logo found by `extract`) inside ±10% of its box. `layoutStress` = elements that overflow or gain
lines, after vs before. Mocks (`templates/mock-sites/`) gain `{{LOGO_SVG}}`, display/text font slots. `cli_site`
implements `site extract|competitors|apply` by running `site_palette.py` with `sys.executable`.

The tool was Node + playwright-core until 0.2; it is now Python (standard library) + a Chromium-based browser. The
JavaScript that runs in the page is unchanged in `site/site_engine.js` (page functions are sent with their source,
as `page.evaluate` did); the pure functions of the old Node side (`buildRoles`, `layoutStress`, `parkedReason`, the
colour and font libraries) run unchanged in a blank engine page of the same browser, so the arithmetic is the same
JavaScript. Values cross the protocol as a tree that keeps NaN, ±Infinity, −0 and undefined; JSON files are written
exactly as `JSON.stringify(v, null, 2)` writes them. What `browserlib.py` does (its `site` profile) for each
playwright-core feature used:

| Playwright (Node tool) | CDP in `browserlib.py` |
|---|---|
| `chromium.launch({headless})` | the one candidate list of §4.7 (the same browser as the cards); Playwright 1.63's switches except `--no-sandbox` (start-up below); `--remote-debugging-pipe` + `--no-startup-window` on POSIX (over the websocket port Chrome orders custom properties and rasterizes images differently), websocket port on Windows |
| `browser.newContext({viewport, deviceScaleFactor, isMobile, hasTouch, userAgent, reducedMotion, colorScheme, bypassCSP, locale, ignoreHTTPSErrors})` | `Target.createBrowserContext` + paused `Target.createTarget` (auto-attach, `waitForDebuggerOnStart`); then, in Playwright's order: `Page.enable`, `Log.enable`, lifecycle events, `Runtime.enable`, utility world, `Network.enable`, `Target.setAutoAttach`, `Emulation.setFocusEmulationEnabled`, `Page.setBypassCSP`, `Security.setIgnoreCertificateErrors` (only with --ignore-cert-errors), `Browser.setWindowBounds`, `Emulation.setDeviceMetricsOverride` (+ screen orientation), `Emulation.setTouchEmulationEnabled`, `Emulation.setUserAgentOverride` (+ client hints), `Emulation.setLocaleOverride`, `Page.setFontFamilies` (headless defaults), `Emulation.setEmulatedMedia`, `Runtime.runIfWaitingForDebugger` |
| `page.goto(url, {waitUntil: 'domcontentloaded', timeout})` | `Page.navigate` → first committed document → `DOMContentLoaded` lifecycle event; response = the main document's final `Network.responseReceived`; error texts as Playwright's (`page.goto: net::… at URL`) |
| `page.waitForLoadState('networkidle')` | per-frame inflight requests (favicon, EventSource excluded), 500 ms idle timer, page idle when every frame is, sticky until the next commit |
| `page.evaluate(fn, arg)` | `Runtime.evaluate` of `(fn)(arg)` in the main world, awaited, result by value through the tree |
| `page.addStyleTag({content})` | the same `<style>` insertion; plus the capture listeners Playwright's injected script registers when it first describes the returned handle (non-passive touch listeners change image rasterization) |
| `page.screenshot({animations: 'disabled', caret: 'hide', fullPage, clip})` | screenshot preparation in every frame's utility world (finish/cancel animations, hide carets), `document.fonts.ready`, `Page.getLayoutMetrics`, `Page.captureScreenshot` with Playwright's clip and `captureBeyondViewport` |
| `locator(sel).first().screenshot()` | visible + stable (two animation frames) check, `DOM.scrollIntoViewIfNeeded`, `DOM.getBoxModel`, enclosing integer rect |
| `newCDPSession` + `Page.captureScreenshot` (header) | the same call on the page session |
| `page.emulateMedia({colorScheme})` | `Emulation.setEmulatedMedia` on every frame session |
| `page.route('**/*')` + `route.fetch()` + `route.fulfill()` (stylesheets) | `Fetch.enable` for stylesheets at the response stage + `Network.setCacheDisabled`; `Fetch.getResponseBody`, rewrite in the engine page, `Fetch.fulfillRequest` (redirects continue) |
| `page.on('response')` + `response.text()` (stylesheets) | body read with `Network.getResponseBody` as soon as each OK stylesheet finishes |
| `context.request.get(src)` (logo download) | `urllib` GET, 20 s, ≤ 5 http(s) redirects, browser user agent, TLS verified (a certificate error skips the logo with a warning; `--ignore-cert-errors` does not change this) |
| `browser.newPage()` for the k-means of the screenshot | the engine page |
| OOPIFs and workers | `Target.setAutoAttach` on the page; iframes get the same set-up, workers `Runtime`/`Network`; their requests count for network idle |
| `competitors --concurrency 3` | three browsers over the pipe (one client each), or three websocket clients |
| a page target that crashes (`Inspector.targetCrashed`) | `TargetCrashed` at once, not a time-out; the site command closes its browser and runs once more with the next candidate that starts and reports another `Browser.version` (issue #8; a second install of the same product is skipped), saying so on stderr; with none, it stops with a message naming `BRAND_IDENTITY_BROWSER` and the mock pages |

Equivalence (2026-10-03, Chrome for Testing 153, Linux): on the 25 fixture/mock cases every output file, stdout and
exit code is the same as the Node tool's (204 files; PNGs byte for byte, JSON identical apart from timestamps). On
live sites both tools vary run to run (content, custom-property enumeration order, a few anti-aliased pixels); the
differences between them are of the same kind.

### 4.7 Presentation: `render_png.py`, `identity_card.py`, `identity_board.py`, `kit_build.py`

- `render(html, out, width, height, pdf=False, pages=False, probe=True) -> dict`: one CDP session; returns
  `{png|pdf|pages, fonts: [{family, weight, status}], overflow: [selector…], text_contrast: [{selector, ratio,
  required}], logo_px: {selector: px}}`. Font gate: every expected family+weight has a `FontFace` with status
  `loaded` and each text role's computed family resolves to it (not `document.fonts.check`). `--pages`: clip-screenshot
  each `.page` element in the same session. PDF check: every used family appears as `/BaseFont` with `/FontFile2` or
  `/FontFile3`; Type3 = a variable font leaked through → gate.
- Text contrast probe: ≥ 4.5:1 (≥ 3:1 large text; weight ≤ 300 or high-contrast serif → 4.5:1, heuristic).
- Templates in `templates/{card,board,kit}/`, filled from identity.json; local `@font-face` from the cache instances;
  no external requests in outputs.
- `BRAND_IDENTITY_BROWSER=none` (any case) hides every browser (for CI's browserless job).
- **One browser layer** (`browserlib.py`): the site tool and the render path use the same candidate list, the same
  start-up and the same DevTools client; `render_png` imports `browserlib`, never the other way round.
- **Candidates** (`browserlib.candidates()`, printed by `render_png.py --which` and `brand.py check`): with
  `BRAND_IDENTITY_BROWSER` set, that value is the whole list (one path, or several separated by `os.pathsep`; a
  value naming no existing file is an error that names the variable, not a silent fall-back to discovery); else
  `CHROMIUM_PATH` as a hint, then Google Chrome, Chromium, Microsoft Edge, Playwright's Chromium, Brave, Playwright's
  headless shell. A browser that does not start hands over to the next one of the list
  (`browserlib.first_that_starts`), one error line per candidate; one that exited during start-up is not started
  again in that process, a time-out is tried again on the next call. Nothing is written to disk about which browser
  worked.
- **Start-up** (both profiles): the browser starts with its sandbox. If it exits during start-up (a container or CI
  runner without user namespaces: "No usable sandbox!"), it starts once more with `--no-sandbox`, and that browser
  keeps the flag for the rest of the process; as root the flag is set from the start. The stderr line that explains
  a failed start goes into the error. On POSIX each browser gets a short `TMPDIR` of its own (`bi-sock-*`, 0700, in
  the temp folder or, when that is too long for the 104-byte socket path of macOS, `/tmp`, `/var/tmp` or the user
  cache), removed with its profile when the browser closes. DevTools runs over a pipe on Linux and macOS and on a
  random local port on Windows (`BRAND_IDENTITY_CDP=websocket` takes the port anywhere, for diagnosis); a pipe-driven
  browser runs in its own process session, so a signal to the skill's process group does not stop it behind the
  skill's own close, and it still exits when its pipe closes (even when the skill is killed); without
  `--remote-allow-origins`; localhost DevTools requests bypass any proxy; the socket path comes from
  `DevToolsActivePort` and no HTTP request is made. `brand.py check` really starts the browser on `about:blank`,
  reports every candidate it tried with its reason, and says when it needed `--no-sandbox` or when no folder is
  short enough for the socket.
- **Two profiles:** `site` (Playwright's command line, an incognito browser context per page) for third-party pages;
  `render` (software GL through ANGLE, file access from `file://` pages so a card can load fonts outside its folder)
  for the skill's own pages. A third-party page never opens in the render profile.
- **One render session per process** (`browserlib.session()`): the first render starts it, every later render of
  the command uses it, each page in its own window and browser context, closed afterwards. A build starts it in the
  background while its first set builds (`browserlib.prestart`, warmed with one small screenshot), draws its cards
  together and then the board and review together (`render_png.render_many` / `screenshot_many`, `BATCH` = 4 pages
  at a time; one page's error is its own result). A canonical build with a live site starts two browsers: the
  render session and the `site_palette.py` child's site browser. The session closes when the command returns
  (`brand._main`'s `finally`), at `atexit`, and on SIGTERM (the four CLI entries exit 143, `sigterm.py`);
  `site_preview` ends its `site_palette.py` child when it is interrupted. A browser that died is started once more;
  a crashed page is drawn again once with the same browser, the session reopened (the render path does not change
  browser in the middle of a build). A screenshot that fails with "Unable to capture screenshot" is tried once more
  with a note on stderr; one whose page's renderer went away is a crash. `BRAND_IDENTITY_SESSION=off` draws with a
  browser per call (diagnosis, `docs/testing.md`).

### 4.8 Registries: `components.py`, `targets.py`

An identity set is made of registered components, and the kit of registered targets. Everything that used to list
logo, type and palette by hand (the contract, `init`, findings text, sync, build, card checks, the table, kit pages,
`mix`) reads the registries.

**`components.ComponentSpec`** (`register`, `unregister` (not for built-ins), `get`, `names(stage)`,
`ordered(surface)`, `finding_components`):

| Field | Meaning |
|---|---|
| `name` | `^[a-z][a-z0-9-]*$`; not `cohesion`, `card`, `kit` or `site` (`RESERVED`: finding components that are not registry components) |
| `stage` | `set`: lives before the pick (sets.json, card, table, kit); `system`: after the pick (kit pages and targets only) |
| `modes` | default `new`, `refresh`, `keep`, `none` |
| `identity_keys`, `entry_keys` | the sets.json identity keys and entry keys it owns; `mix` copies them with the component |
| `rank` | `{"build" \| "check" \| "kit": int}`; missing = after the ranked built-ins, in registration order |
| `validate(data, need)` | its part of the identity contract |
| `sync(entry, rec, write)` | runs in draft_sync after the merge, before the check |
| `build(ctx: BuildCtx) -> findings` | its build step (`BuildCtx`: work, set_dir, ident, entry, brief, rec, palette) |
| `present(k)`, `card_block`, `table_cell`, `table_cell_html`, `kit_pages(k, full)` | presentation |
| `load(set_dir)` | system stage: the component's data for the kit, or None (then the component is left out) |

Sync hooks run for set-stage components only; a system component gets its data through `load`.
Built-ins: `logo` (build 30, check 20, kit 10; owns `logo` and the entry's symbol, small symbol, wordmark detail, app
icon and misuse drawings), `type` (20, 10, 30; owns `type`) and `palette` (10, 30, 20; owns `palette_build` and the
entry's `palette`). So the build order is palette, type, logo; the check order type, logo, palette; the kit order
logo, palette, type.

**`targets.TargetSpec`** (`register`, `unregister`, `get`, `names(phase)`, `owns(spec, rel)`):

| Field | Meaning |
|---|---|
| `name` | `^[a-z][a-z0-9-]*$`; the name `--only`/`--skip` take |
| `phase` | `kit`; `build` is reserved (no target runs in it yet) |
| `outputs` | what it may write, relative to `kit/<SET>/`: a tree (`pages/`), a root file (`fonts.md`) or a root pattern (`*-guidelines.pdf`) |
| `requires` | component names that must be present (a system component when `load` gave data) |
| `build(k, kit_dir, ctx) -> dict` | its result keys, `findings`, and `failed: True` for a result that must never count as fresh |
| `inputs_sha(set_dir, full, scale)` | its own inputs hash; None = the kit's |

Built-ins, in run order: `pages` (`pages/`, `*-guidelines.pdf`), `fonts` (`fonts.md`), `tokens` (`tokens/`), `logo`
(`logo/`). Each target's result keys must be unique across targets: the kit's result is the targets' parts merged,
and a target record whose result disagrees with the manifest's top-level result is stale (§7.3), so two targets
returning the same key would keep one of them rebuilding. Only files under a target's `outputs` are recorded: a file
a target writes elsewhere is neither listed nor cleaned.

**Adding a component:** a module with its hooks, its `register(ComponentSpec(...))` in `components.py`, and its text
in `assets/i18n/en.json` and `tr.json`. A set-stage component added after work folders exist needs an
`identitylib.UPCASTS` step for the old folders, which adds its `components.<name>` entry with mode `none`. A new
target is a `register(TargetSpec(...))` in `targets.py` with its build hook.

## 5. AI defaults (`assets/ai-defaults.json` + `references/ai-defaults.md`)

Section **A. model defaults** (measured with `tools/ai_defaults_experiment.py`, dated with model versions) and **B. category
clichés** (patterns common in human-made logos of some categories). Entry `{id, section, component, match: {fonts?: [...], oklch_regions?:
[{L:[a,b],C:[a,b],h:[a,b]}], logo_tags?: [...]}, note}`. `ai-defaults.json` holds the `logo.tags` vocabulary (literal-object,
hidden-letter, negative-space, circle-container, local-nod, spark, gradient-orb, initial-in-rounded-square, …). The
audit only flags; a flag needs `defaults_used[].why` grounded in the brief. "Feels warm/premium" is not a reason.

## 6. The skill's judgement (SKILL.md + references)

### 6.1 Principles (short)
Mechanism first; one loud thing; differentiate against the user's real competitors; look at every render; a logo
identifies, it does not explain; literal marks are a cost/benefit choice; display type does voice, text type does
reading; colour = hue + chroma + lightness + ground; measurement finds what is broken, taste decides what is good.

### 6.2 Flow and turn plan (written into SKILL.md)
1 load skill · 1 `check` + `init` · 1 intake question · (site: 1 extract, 1 competitors) · 1 read references ·
1 font search · 1 write `sets.json` · 1 `logos` · 1 look at the sheet · 1 parallel edits · 1 `logos` · 1 look ·
1 `build` · 1 look at `review.png` · 1 answer = **~16–20 turns** without fixes, ≤ 30 with gate fixes and site work.
Logo craft: 4–6 one-sentence ideas per set, build one, ≤ 2 look-and-fix rounds, one defect per mark per round.
Independent commands go in one turn.

### 6.3 Reflex test (no bans)
"Would I propose this same font / palette / mark idea for another brand in this sector?" If yes, justify it from the
brief or change it. At least one set is built without any defaults-list item.

## 7. Presentation

Swiss/editorial: top meta strip, big title, generous margins, 12-column
grid, quiet ground. The template is fixed; the set's fonts and palette paint it. One layout in v1.

### 7.1 Card (1600×1000)
Meta strip `Brand · → [A] SET NAME · IDENTITY DIRECTIONS · v0.1 · date · A/3` → name + mechanism → logo hero
(colour) + one-colour 64/32/16 row → axes strip → palette proportion band (role names, hex) → type specimen (brand
name + a real sentence in each brief language, both roles, weights) → one mini application (site header or business
card) → checks row (gates ✔/✘, flags) → footer. `none` blocks collapse; `keep` blocks show the user's asset tagged
"kept"; FAILED sets show the gate message.

### 7.2 Board, review image and table
`board.png`: cards side by side, RECOMMENDED framed; with a site, each card's applied first screen + header close-up,
read from `site/apply.json` (the last `site apply`, live or mock).
`review.png` for the model: ≤ 2000 px long edge, 2×2 grid, logo rows legible. Table (`table.md` + on the board):
set · mechanism · then one column per component in `new`/`refresh` · where it differs · risks/flags. Components in
`keep`/`none` get no column; a single-component request gives set · mechanism · that component · where it differs ·
risks.

### 7.3 Kit (after the pick)
≥ 8 pages, reference page template (meta strip `→ [ n.m ] SECTION`, `BRAND GUIDELINES · VERSION · date · page`):
1 Cover · 2 Brand idea · 3 Logo (primary, construction, clear space) · 4 Variations + minimum sizes (px, mm) ·
5 Logo on colour (2×2) + 4–6 misuses · 6 Colours (proportion bands, 80/50/20 tints, HEX/RGB/OKLCH, Lab D50;
"ask your printer for CMYK/Pantone with their profile"; past six full rows the extended colours become name + HEX
rows) · 7 Typography (roles, weight columns: at most four, at least one per role, so every face is embedded; giant
"Aa", scale, features, licence line, embed code with the mono variable) · 8 Applications (business card, social
avatar, site header).
Outputs (per set, `kit/<SET>/`): `pages/*.png`, `<brand>-guidelines.pdf`, `logo/` (variants SVG+PNG), `tokens/`
(`export_tokens.py`, plus font CSS variables), `fonts.md` (sources, licences, links; no font files), `.manifest.json`
(`brand-identity/kit-manifest@1`).
The kit is built target by target (§4.8). The manifest keeps the union of the files, the whole kit's result and
inputs hash (None unless every target was built from the same hash), and under `targets` one record per target: its
inputs hash, the files it wrote, its part of the result and the i18n keys it fell back on. A target records only the
files it changed under its own `outputs`, so a foreign file rewritten during the build is never recorded and never
deleted.
A target is fresh, and not built again, when its record holds the same inputs hash, every file it lists exists, its
result is not `failed` (a failed `export_tokens` or `logolib.variants` step is retried on the next `kit` run), and
the manifest's top-level result still holds its part. When every target is fresh nothing is written and the recorded
result comes back. A stale target first deletes the files its record lists, contained by real path inside the kit
folder (a symlinked tree pointing outside is never deleted through), then the folders that became empty. A manifest
from v1.2 wave 1 (no `targets`) gives each target the listed files it owns and no hash, so each rebuilds once.
Without a manifest (a v1.1 kit), a plain `kit` first deletes the targets' trees and root files (`pages/`, `tokens/`,
`logo/`, the root `*-guidelines.pdf` and `fonts.md`). Other files are kept.
`--only a,b` / `--skip a,b` (one or the other; unknown names and an empty list are refused with the list of kit
targets, exit 2) rebuild the
chosen targets even when fresh; the others are not touched, their files stay and their records carry over. A folder
without a manifest is not cleaned up front: every target gets the files on disk it owns as its record, so a chosen
target deletes exactly those before it rebuilds and an unchosen one at its next build. The result and `passed`
always describe the whole kit. After such a run, an unchosen target whose record has no result or was built from
other inputs is printed as `stale: <names> (run kit without --only/--skip)` instead of the gate pass line, and only the
results that exist are printed. To force a full kit rebuild, delete its `.manifest.json`.
`--full` adds grid, iconography, imagery, dark mode and accessibility pages. Pages for `none` components are omitted.

**Misuse page.** `logo.misuse` = 4–6 items, each either `{"do": <generic>}` or `{"svg": <path>, "label": <text>}`.
Generic (`identitylib.MISUSE_GENERIC`), drawn by the kit from the real logo with the label from i18n: `stretch`,
`rotate`, `recolour` (off-palette hue), `effects` (drop shadow), `outline`, `low-contrast`, `crowd` (text blocks
inside the clear space), `rearrange` (wordmark then an oversized symbol; symbol+wordmark logos only). Brand-specific:
a model-drawn wrong version of this logo (`svg`, relative path in the set folder, usually `logo/misuse-N.svg` from
`sets.json` `misuse_svgs`) and its label in doc_lang. The kit sanitises it with an allow-list (svg, g, path, circle,
ellipse, rect, polygon, polyline, line; no `<text>`, `<image>`, `<script>`, `<style>`, `<use>`, filters, event
attributes, `href`, `url()` or `data-op`; a positive viewBox) and paints `data-color` roles from the palette; a
rejected or missing file is a `kit.misuse.svg` gate and the tile is left out. Validation (identitylib): 4–6 items,
known generic ids, no duplicates, `rearrange` only on symbol+wordmark, svg a relative `.svg` path without `..`,
label ≤ 90 characters. Rule (warn, not a ban): a `new`/`refresh` logo with no brand-specific item gets
`kit.misuse.generic`; without the field the six default generic items are drawn (`MISUSE_DEFAULT`) with the same
warn. Kept logos may list brand-specific items; they get no warn. Layout: 4 items 2×2, 5 items 3 + 2, 6 items 3×2;
the tiles are not probed for logo contrast (they are wrong on purpose).

## 8. References (English cards; caps CI-checked; a Create run reads ≤ 24 KB)

The caps (KB) live in `tools/reference_caps.json`; the smoke test reads them from there.

| File | Cap | Source |
|---|---|---|
| `cohesion.md` | 5 KB | axes, mechanism, set difference, colour–type interplay, mixing |
| `type.md` | 6 KB | selection, pairing modes, checks, licences, rendering policy, competitor type map |
| `logo.md` | 6 KB | logo craft: process, SVG construction, checks, optical corrections |
| `ai-defaults.md` | 3 KB | §5 |
| `color.md` | 5 KB | brand colour strategy, architecture, pairing |
| `kit.md` | 5 KB | kit anatomy, real guideline examples and inspiration sources as links |
| `accessibility.md`, `reproduction.md`, `critique.md`, `site-preview.md`, `tokens-export.md`, `discovery-brief.md` | 4 KB each | trimmed; read only when needed |

## 9. Budget

Measured with `tools/measure_run.py` (turn = unique assistant `message.id`; tokens ≈ bytes/2.6) on real Opus runs:
3 sets of logo + type + palette, to the checkpoint. v1.2 figures: three runs of the eval case `create-no-site-full`
(`docs/testing.md` § Budget); the eval cases cap Create runs at `max_turns: 38`.

| | Measured | Release ceiling |
|---|---|---|
| Turns | v1.1: mean 40.5; v1.2: median 23 (25 by the eval CLI's count), runs 15–26 | 38 per run, median ≤ 30 (v1.2; was 45) |
| Peak context | 160 K | 175 K |
| Billed-input-equivalent (input 1, cache write 1.25, cache read 0.1, output 5) | 0.86 M | 1.0 M |
| Image reads | 6 | 8 |
| SKILL.md / description | 8,192 bytes (v1.2) / 494 chars | 8 KB / 600 chars (CI) |

## 10. Quality gates

Unit tests (Linux, macOS, Windows; Python 3.10 and 3.13, nightly 3.14; they include the live-site tool on fixture
pages), the smoke test, `claude plugin validate --strict` and `agy plugin validate --strict` (smoke test, when the CLIs
are installed; CI installs `claude`, not `agy`), byte caps for SKILL.md and references, and the end-to-end checks described in `docs/testing.md`.
