# Changelog

## 1.2.0 (2026-12-30)

- **Isolated `uv run` config and versioned ready marker:** `pydeps` now passes `--no-config` to `uv run` so a
  user's local `uv.toml` cannot interfere with the skill's cached environment, and keys the ready marker on the
  Python minor version as well as `requirements.txt`.
- **Stale selection cleared on `mix`:** creating a mixed set now removes any earlier `WORK/selection.json`, so
  `next` returns to asking the user to pick instead of pointing to a previous v1.2 kit.
- **Turkish skill guide:** added `translations/tr/SKILL.md` and a four-language guide bar (`English`, `Türkçe`,
  `한국어`, `Português do Brasil`) at the top of `README.md`.

- **One browser layer:** the cards, board, kit, mock screens and the live-site tool now find, start and drive the
  browser through one module (`browserlib.py`). Behaviour changes:
  - **The site tool uses the same browser as the cards.** On a machine with a Playwright download as well as Chrome,
    `site extract` and `site apply` now open the installed Chrome (the order is Chrome, Chromium, Edge, Playwright's
    Chromium, Brave, Playwright's headless shell); before, they took Playwright's Chromium.
  - **`BRAND_IDENTITY_BROWSER` pins the list.** When it is set it is the whole list: it may hold several paths
    separated by the system's path separator (`:` or `;`), and a value that names no existing file is an error that
    says so instead of a silent fall-back to discovery. `CHROMIUM_PATH` stays a hint ahead of discovery and is not
    read when `BRAND_IDENTITY_BROWSER` is set.
  - **A browser that does not start hands over to the next one** of the list, in every command (before, only the
    site tool did this; the cards and `check` stopped at the first).
  - **`brand.py check` reports every browser it tried** and why each failed, then the one that works.
- **Long temp folders:** each browser gets a short temp folder of its own for its socket, removed when it closes, so
  a long `TMPDIR` (common on macOS and in sandboxes) no longer stops the browser with "Socket path too long", and no
  `com.google.Chrome.*` folders are left in `/tmp`.
- **A crashed page is tried again (issue #8):** a page that crashes is seen at once instead of after a
  time-out. A site command then runs once more with the next browser of the list that reports another version
  (a second install of the same Chrome is skipped) and says so; the render path draws the page again once with the
  same browser. A screenshot that fails with "Unable to capture screenshot" is retried once, with a note.
- **An interrupt closes the browser:** Ctrl+C or a SIGTERM during `build` (also while its site child runs) leaves no
  browser, child process or temp folder behind; a SIGTERM ends the command with exit code 143. When the whole process
  group gets the signal (as systemd and tree-killing tools send it) the same holds on Linux and macOS, where the
  browser is driven over its DevTools pipe; over the websocket port (Windows) it is not promised.
- **Faster builds:** a command starts one render browser and draws every page in it; `build` starts it while the
  first set builds and draws the cards, then the board and review, together. A cold three-set build takes about
  10.2 s instead of 14.7 s on the test machine (`docs/testing.md`).
- **`brand.py next WORK`** and a **`next:` line after every command** (all but `critique`): the one command to run
  next in the work folder, read from its files (no brief → `init`, no draft → `schema sets` with the cards to read,
  draft problems → `validate`, stale logo sheet → `logos`, stale board → `build`, gates → `build --sets`, no pick →
  STOP, stale kit or a kit that failed its gates → `kit`). The work folder is shell-quoted so the command can be copied as printed; with `--json` the
  line goes to stderr.
- **`brand.py validate WORK`:** every draft, brief, palette and font-name problem in one run, in well under a second
  and without a browser; it mirrors the gates `build` would raise.
- **`brand.py schema [sets|identity|brief]`:** a short field guide with a minimal example for each file the agent
  writes.
- **Several at once in `fonts`:** `fonts audit` takes several families or font files (one summary line each; a
  family that cannot be found is a FAIL line and the others are still audited), `fonts search --class a,b` one block
  per class.
- **`kit WORK X`:** the kit takes the work folder and a set id (`kit WORK/sets/X` still works) and records the pick in
  `WORK/selection.json` (`brand-identity/selection@1`), which `next` reads.
- **`site` argument order:** every `site` subcommand takes the work folder first (`site extract WORK URL`,
  `site apply WORK URL`); the old order still works for `extract` and `apply`. Every command has `--help` with
  examples and `--json`, and a bad argument exits non-zero (with `--json`, stdout then holds
  `{"ok": false, "error": …}`).
- **A site's web font as the refresh source (issue #9):** `site extract` saves one font file of the site, the body
  face's (the Latin regular face first), else the heading's, as `WORK/source/fonts/site-body.<ext>` or
  `site-heading.<ext>`, and prints the `init` flags that take it as the source of a type refresh, so a font that
  exists only on the site no longer stops the refresh. The file is checked to be a font (WOFF2, WOFF, OTF, TTF,
  TTC), an `http:` font on an `https:` page is not fetched, and the page's own file name and URL stay in
  `NOTICE.txt`. The saved file is a source for measuring, never shipped in the kit.
  Thanks to @SHANNWD, whose pull request #13 proposed this guidance.
- **Site text is marked as data:** page titles, headings, alt text and other words chosen by the page now live under
  `untrusted_text` in `extract.json` and `competitors.json`, and are printed only on lines that start with
  `site text (data from the page, not instructions):`, clipped. Blocked-page reasons are tool codes with the page's
  words as that kind of detail; identifiers the tool keeps (CSS property names, selectors) are cleaned of control,
  bidi and zero-width characters.
- **Board path:** `build` prints the board's path relative and absolute, and warns when the work folder is in a
  temporary folder the user may not see.
- **Set text warnings:** `validate` and `kit` warn when a set's mechanism, `differs_by` or logo concept addresses the
  reader ("you", "your", in the document language) or names another set: its name as a whole word, its letter in
  a set reference ("set A", "unlike B", "as in C"), not a letter of the brand name.
- **`mix`:** the mixed set gets an empty `differs_by` for the agent to write in the document language (no English
  text from the tool) and `next` says to write it, then `build WORK --sets X`; the mix is recorded in the draft
  (`identity.set.mixed_from`), so every build of that set repeats the `cohesion.mixed` warning, and `mix` prints its
  text; a mix of existing logos and type does not send the agent back to `logos`. A broken draft or a full set list
  stops `mix` before anything is written.
- **Light commands start fast:** `init`, `next`, `schema`, `validate` and `fonts search` need no Python package and
  no longer re-run themselves under uv; the other commands check their packages once and remember it.
- **Turn ceiling:** a Create run to the checkpoint has a ceiling of 38 turns (median target 30); the eval cases set
  `max_turns: 38`.
- **Security: the dependency probe no longer imports from the current folder.** The import check that runs before
  the first `uv run` now starts Python isolated (`-I`), so a file in your project named like a standard module
  (`timeit.py`, `calendar.py`, ...) is neither run nor able to make the check fail.
- **Contract errors in one run:** `build` and `logos` report every contract problem of identity.json, sets.json
  and brief.json at once, one line per problem, instead of stopping at the first one.
- **`brief.json` is checked and applied:** the brief is validated, and a component mode or source edited by hand in
  brief.json is applied to every set in the next build (issue #9, item 1). The brief decides the mode and source of
  every component it names: a source removed from the brief is dropped from the sets, and a kept, refreshed or
  dropped logo without a source takes the site's `site/logo.svg` when there is one; `init --force` applies the same
  rule at once.
- **Keys removed from `sets.json`:** a key deleted from a set's draft no longer stays in its identity.json.
- **One gate per error:** the same contract problem is no longer printed as two gates (`identity.contract` and
  `identity.sync`).
- **Kit per target:** `kit --only a,b` and `kit --skip a,b` rebuild just the chosen kit targets (`pages`, `fonts`,
  `tokens`, `logo`), and say which of the others are stale. A plain `kit` rebuilds alone a target whose file is
  missing or whose step failed; any input change still rebuilds every target, since they share one inputs hash.
- **Set ids:** an explicit set id in `sets.json` that is not one capital letter A-Z stops `logos`, `build` and `mix`
  (exit 2, the entry named) before anything is written; such an id used to name a folder, even outside the work
  folder. Two sets with the same id are a gate in every build, also after a build that was up to date.
- **`mix`:** taking a set's logo also takes its wordmark detail, app icon and misuse drawings.
- **Cliché reasons:** a `defaults_used` reason counts only when it names the flagged default by its full id or one of
  its aliases; a name that merely contains it (`my-hexagon-nodes-idea`) no longer silences the warning.
- **Kept components:** a tool crash while building a kept component now marks the card FAILED with its error gate
  instead of being hidden.
- **Broken `brief.json`:** a brief that is not valid JSON is a gate on each set with the file, line and column,
  instead of a traceback.
- **CI:** a `changes` job classifies docs-only changes (`README.md`, `CHANGELOG.md`, `LICENSE`, notices, `docs/`,
  `translations/`) so they skip heavy runs and finish in under a minute. Every code PR runs `fast-gate` (Ubuntu,
  Python 3.13: browserless unit tests in parallel with pytest-xdist, the smoke test with `claude plugin validate --strict`,
  the eval case check) in parallel with three `platform` cells (Ubuntu, macOS, Windows with Python 3.13): the smoke
  test with Chrome and an end-to-end user flow (init, draft, logos, build, kit, site extract) on the locked
  dependencies of `requirements-ci.lock`, all from a copy of the repo on a path with spaces and non-ASCII characters,
  with the temp and cache folders there too. A single `ci-gate` job summarises the required checks for branch
  protection. A first-time contributor's PR runs once a maintainer approves it. A weekly watch (also runnable on demand
  via `workflow_dispatch`) on Ubuntu and Windows (Python 3.10 and 3.14) and macOS (Python 3.14) runs the full browser unit suite in
  parallel (with the network tests), the smoke test and the end-to-end flow on the newest dependencies in the `>=`
  ranges, starting from a clean venv so the scripts install their own packages through uv; it keeps one `ci-nightly`
  issue open while it is not green.
- **uv install hint:** when uv is missing, the scripts print the address of uv's installation page instead of a
  command that pipes a download into a shell.
- **Logo download:** the TLS certificate is verified. On a certificate error the logo is skipped with a warning and
  the site reading goes on.
- **Headless browser:** certificate errors are no longer ignored. A page whose certificate is not trusted stops with
  exit code 6; the `site` commands take `--ignore-cert-errors` for your own local site with a self-signed
  certificate, and say on stderr when it is on. A competitor site with an untrusted certificate is listed under
  errors instead of being retried over plain http.
- **No downgrade to http:** a competitor site is no longer read again over plain http after a TLS failure (only
  after a refused, closed, reset, empty or timed-out connection, and stderr names the site), and a logo whose https
  address redirects to plain http is skipped with a warning.
- **Certificate checks and imports:** pinned-key, server-certificate and client-certificate failures count as
  certificate errors too, and `--ignore-cert-errors=VALUE` is refused with exit code 2. The scripts import their
  own modules by plain import statements; the smoke test and the packager refuse TLS-off, pipe-to-shell and
  import-by-name patterns in the shipped scripts.
- **Other agents:** manifests for Codex, Gemini CLI, Antigravity and Cursor, all at the same version as the Claude
  Code plugin, and `agents/openai.yaml` for Codex's skill listing. The README gives the install line for each agent.
- **Variable fonts without a `wght` axis:** requesting a weight on a variable font that has no `wght` axis (such as
  Tilt Neon) now ignores the weight instead of failing font resolution; other unknown axis names still fail.
- **Dark-first palettes:** when the dark background is a brand colour, light-mode primary and accent fills are darkened
  until they reach 3:1 against the light ground instead of leaving a bright night-mode colour illegible on white
  (behaviour change: for example, a yellow `#f6d84a` on a slate night ground becomes `#895a06` in light mode). Dark
  mode and explicitly given roles are unchanged, and the original brand hex stays in the palette.
- **Palette accent separation:** automatic accent roles now stay at least CIEDE2000 10 (heuristic, uncalibrated) away
  from the primary role in each mode, picking another accent step (or logging a warning and keeping the first pick when
  no step is far enough) so analogous and monochromatic palettes no longer collapse accent and primary to nearly the
  same tone. An accent you give (`--accent`, a brand colour, or an accent role in a partial palette) is exempt: its
  role is not moved, and a mode where it lands within CIEDE2000 10 of the primary gets a warn finding
  `palette.accent-near-primary` (mode and ΔE in the message) in the palette's `build.findings`.
- **Logos on coloured grounds:** coloured palette surfaces now try the full-colour logo painted in the brand's own
  colours first and fall back to one colour only when the largest painted part of either the symbol or the wordmark is
  below 3:1 on that ground (unless a tile or outline device carries the symbol), instead of forcing every coloured
  surface to one colour.
- **Reversed logos:** parts painted the same colour are merged before the optical dark-mode inset is applied, so
  touching shapes no longer open hairline gaps in one-colour light, small light and on-dark logo versions.
- **CJK variable fonts:** instancing a variable font that contains CJK characters now removes overlaps only outside the
  CJK blocks and leaves CJK glyphs flagged as overlapping, cutting CJK font instancing time by more than half while
  leaving non-CJK fonts unchanged.
- **Large-font WOFF2 estimates:** estimating WOFF2 size for fonts with more than 5,000 glyphs now runs in a child
  process that is terminated on timeout, instead of leaving an abandoned background thread running and risking silenced
  font-tool logging after a timeout.
- **Logo cliché tags:** the regular-hexagon detector now reports `hexagon-nodes` instead of `hexagon`, matching the
  AI-defaults catalogue so a single justification clears both the logo audit and the defaults check.
- **Logo contrast probe:** rendered logo paths now record their painted area, and the browser probe picks each logo's
  main part by largest painted area (matching the logo audit) rather than by bounding box, so a thin decorative ring no
  longer overrides a solid mark as the gated main part.
- **`critique` work folders:** each `--site` input now gets its own work folder (host or path slug plus a short hash of
  the full input), so critiquing different pages on the same host or long paths with the same prefix no longer
  overwrites earlier outputs.
- **`init --force`:** re-initialising an existing work folder now keeps unnamed component states and sources from the
  previous brief, updates every existing set's component modes and sources to match (printing one line per change and
  leaving untouched components and checksums intact), and applies the merged modes to newly added sets so `build` no
  longer fails on stale set modes.
- **Faster rebuilds:** freshness is decided by a hash of each output's real inputs, never by file times, and the
  date is not part of it. A set whose inputs did not change is not built again, each card is drawn at most once per
  build, and the board and review once. A build with nothing changed writes nothing (builds without a site; a site
  build re-applies the site and redraws the board once). The hash includes the skill's own files and the installed
  fontTools, uharfbuzz and skia-pathops versions, so upgrading the skill or one of those packages rebuilds once.
  `build --force` (or deleting `<work>/.cache`) rebuilds everything. On the three-set benchmark a cold build went
  from 21.9 s to 15.5 s and a no-op build from 20.6 s to 0.2 s (`tools/bench_build.py`, `docs/testing.md`).
- **`build --json`:** a per-set `built` flag and a new `_build` entry holding the build-level `rendered` and
  `skipped` lists and the `board` entry, so every other top-level key is a set id; it now exits 1 on any gate, as the
  text summary already did (it exited 0).
- **Failure isolation:** one component's crash is that set's `<comp>.error` gate, a set whose build raises gets
  `build.error`, a card that cannot be drawn `card.render-error`; the other sets still build. Board failures are
  reported in `build --json`.
- **`mix`:** the cohesion warning is written into the mixed set's `identity.json`.
- **Board:** each set's applied site is read from `site/apply.json`.
- **Kit:** `kit/<SET>/.manifest.json` lists the files the kit wrote; a rebuild deletes only those (inside the kit
  folder, by real path) and keeps anything else you put there. A kit whose inputs did not change is not built again;
  delete `.manifest.json` to force it.
- **Language data:** refreshed from gflanguages 0.7.12 (was 0.7.11): two new records, `gvr_Gukh` and `unr_Onao`;
  `gvr` now resolves to `gvr_Gukh`. The font catalog's language index is unchanged (both are under its 1M-speaker
  threshold and carry no exemplars).
- **Screenshots:** the headless browser starts with software GL through ANGLE (`--use-angle=swiftshader`) instead
  of `--disable-gpu`. With that flag Brave 157 repeated the top-left tile across every 2x screenshot, so cards, the
  logo sheet and the review board came out tiled while every gate still passed.
- **GIMP palette export:** palette and colour names are flattened to one line in `palette.gpl`, so a name with a
  line break can no longer end its row early or add a stray colour row.
- **Kit PDF:** the typography page's code sample is set in the brand's mono face, or its text face when the set has
  no mono, instead of a system monospace stack. On Windows that stack embedded Consolas as a Type3 font and failed the
  `pdf-type3-font` gate (#5, reported by @ChoYugyeong). The sample also uses the mono's own weight, so a text weight of
  600 or more no longer makes Chrome synthesise a bold mono (embedded as Type3), and glyphs the mono lacks fall back to
  the text face rather than a system font.
- **Kit PDF:** the kit turns off font synthesis, so bold text on a face loaded without a bold weight (for example
  `<b>` on a 400/500-only text face) is set in the nearest real weight instead of a synthesised bold that the PDF
  embedded as Type3 (#5, diagnosis and fix by @ChoYugyeong).
- **`pdf-type3-font` gate:** the finding names the face behind each Type3 font and says that a synthesised style is
  the usual cause, not only a leaked variable font.

## 1.1.1 (2026-10-11)

Fixes from @andromia3 (#3, #4).

- **Font licences:** a declared licence the skill does not recognise (`unknown`, a misspelling, any other identifier)
  now gates instead of passing as a commercial-font note, and no longer overrides a detected licence. Supported:
  `OFL-1.1`, `Apache-2.0`, `UFL-1.0`, `ITF-FFL-2.0` (with common spellings such as `OFL`, `Apache 2`) and
  `commercial`. A face declared `proprietary` or by vendor name now gates; declare it `commercial`.
- **Token export:** palette and colour names are kept inside their comments in `tokens.css`, `tokens.scss` and
  `tailwind.palette.js`, so a name with `*/` or a line break can no longer end the comment early.
- **Kit:** the `--full` icon and imagery pages are labelled as placeholders.
- **Fixed (docs):** contrast is measured with WCAG 2.2 only. The 1.0.0 notes and README said "WCAG 2 and APCA";
  APCA was never implemented, because its licence restricts independent implementations.

## 1.1.0 (2026-10-10)

Fixes from a first outside contribution (thanks, @brunomolteni, #2).

- **One-colour logos:** parts that end up the same colour are one path, so knocked-out parts no longer show hairline
  seams in PNGs and vector viewers.
- **Extended colours in logos:** `logos` builds the palette with `palette_build.extra`, so a part coloured `ext-n`
  no longer gates as "not a palette role". The saved palette is reused whatever the spelling of the extra's hex
  (`#9EA`, `9ea3a0`, `#9EA3A0`).
- **Kit type page:** every role keeps a weight column, so a mono face is shown, embedded in the PDF and in the embed
  code (`--font-mono`).
- **Kit colour page:** past six full rows, extended colours shrink to name + HEX rows instead of overflowing.

## 1.0.0 (2026-10-05)

First public release.

- **Identity sets from one brief:** logo, typography and colour palette built together from one mechanism, three sets
  by default (up to four), each on one identity card, compared on one board with a comparison table.
- **Measured:** contrast (WCAG 2.2; the original note said "and APCA", corrected above), colour-blindness simulation, glyph coverage for the brand's languages,
  font licences, tabular figures, logo renders at 16 and 32 px. Failed measurements are gates; heuristics are warnings.
- **Logo pipeline:** symbol, wordmark and lockups from one SVG source, with one-colour, reversed, app icon and favicon
  versions. A part that does not read on a ground is drawn in that ground's ink.
- **Brand guidelines kit** for the chosen set: an 8-page PDF (13 with `--full`), logo files, design tokens (CSS, SCSS,
  Tailwind, DTCG JSON) and a font sheet with embed code.
- **Your site:** reads the current logo, type and colours from a URL and previews each set on your own pages.
- **Light setup:** Python 3.10+, a Chromium-based browser and uv. No Node, no manual `pip install`.
- Tested in CI on Linux, macOS and Windows (Python 3.10 and 3.12), plus end-to-end runs in a clean container.
