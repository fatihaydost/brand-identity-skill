# How brand-identity is tested

## Code

- **1095 unit tests** (`python -m unittest discover -s tests`, run in CI as described under [CI](#ci)). They include
  the live-site tool (`tests/test_site_palette.py`, ported from the former Node tests) on the fixture pages in
  `tests/site/fixtures/`, the bundled language data against gflanguages (`tests/test_languages_data.py`, needs
  `requirements-dev.txt`) and the uv re-run of the entry scripts (`tests/test_pydeps.py`).
- **CI lock** (`requirements-ci.lock`): CI installs the exact, hashed versions in this file so a run can be
  repeated; users get the `>=` ranges of `requirements.txt`, which the weekly watch (`nightly.yml`) exercises.
  `tests/test_ci_lock.py` checks that every requirement is pinned, every pin meets its floor and every pin has a
  hash. Refresh it with
  `uv pip compile --universal --generate-hashes --python-version 3.10 requirements-dev.txt -o requirements-ci.lock`.
- **Node-to-Python equivalence** (when the live-site tool moved from Node + playwright-core to Python + CDP): both
  tools ran the same 25 cases on fixture and mock pages (extract, palette and identity apply, dark mode, bot walls,
  competitors); all 204 output files, stdout and exit codes were identical (PNGs byte for byte, JSON apart from
  timestamps). Live sites vary run to run with either tool.
- **Site tool golden** (`tests/test_site_golden.py`): six fixture cases of `site_palette.py` compared exactly with
  JSON captured with `tools/capture_site_golden.py` from a committed code ref (`_meta.code`, never the working tree):
  first from `af7ba40` under Chrome 158, now from `b964bbe` (P6) under Chrome 159. They run only on the machine that
  captured them (`_meta.machine`, a salted hash of its machine id: fonts and rasteriser change the measurements, so
  CI skips) and with the same browser major version (Chrome 159); otherwise they skip with the reason in the
  message. They also depend on the machine's installed fallback fonts: installing `ttf-ms-fonts` on the capturing
  Arch machine (2026-12-08) changed two cases (`test_extract_svg_logo`, `test_identity_site`) with no code change, so
  the golden is run and captured with a fontconfig file that rejects that package's files (`FONTCONFIG_FILE`).
  Pinning or shipping the fixtures' fallback fonts is a portability item for P7. Moving to Chrome 159 (2026-12-09)
  kept it a regression check: P6's tool matched a capture of `fc48367`'s code under 159 in all six cases before the
  golden was captured again from P6, and the two captures' results are identical.
- **Browser layer diagnosis switches** (not for users; not in SKILL.md): `BRAND_IDENTITY_SESSION=off` draws every
  render with a browser of its own (start, draw, close) instead of the process's one render session, the way every
  render worked before P6. Use it to tell whether a failure comes from sharing the session (a page that sees an
  earlier page's state, a browser left in a bad state) or from the page itself: if a test or a build passes with
  `off` and fails without it, look at the session. `BRAND_IDENTITY_CDP=websocket` takes the DevTools websocket port
  instead of the pipe on Linux and macOS, the transport Windows always uses, so the Windows path can be run on
  Linux.
- **Plain and site pages on macOS:** `tests/test_browser_launch.py`'s check that a plain (render profile) page does
  not get the site profile's reduced-motion emulation asserts the plain page's side on Linux and Windows only. On
  macOS a plain page takes the system's own "Reduce motion" setting (on, on the GitHub runner), so there only the
  site page's emulation is checked, and a plain page that wrongly got it would pass on macOS.
- **Smoke test** (`python tools/smoke_test.py`): every script runs end to end the way an agent calls it, every agent
  manifest carries the same version, no shipped script disables TLS or pipes a download into a shell, SKILL.md stays
  under 8 KB with a description under 600 characters, and each reference card stays under its byte cap.
- **Rendered-output probes**: every card, board and kit page is checked in the browser after it is drawn: fonts
  actually loaded (not a fallback), no clipped text, text contrast, logo size, logo contrast against its own ground,
  fonts embedded in the PDF.

## CI

Two workflows, in `.github/workflows/`:

| Layer | When | Runners | Python | Dependencies | What runs |
|---|---|---|---|---|---|
| `changes` (`ci.yml`) | every PR (a first-time contributor's after a maintainer approves the run), push to `main`, by hand | Ubuntu | system `python3` | none | `tools/ci_changes.py` classifies changed files; docs-only changes (`README.md`, `CHANGELOG.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `TRADEMARKS.md`, `docs/**`, `translations/**`) skip unit tests and heavy platform jobs; anything else fails safe to `code=true` |
| `fast-gate` (`ci.yml`, after `changes`) | same | Ubuntu | 3.13 | locked | on code changes: unit tests with the browser hidden (`BRAND_IDENTITY_BROWSER=none`, `python -m pytest -n auto --dist worksteal -rs tests`) and `claude plugin validate --strict`; always: `tools/smoke_test.py` (without a browser) and `tools/check_eval_cases.py --scaffold` |
| `platform (<os>, <python>)` (`ci.yml`, in parallel with `fast-gate` on code changes) | same (skipped on docs-only changes) | Ubuntu, macOS, Windows (three cells) | 3.13 | locked | from a copy of the repo on a hard path (below): `tools/smoke_test.py` with the runner's Chrome and the end-to-end user flow (`tools/e2e_user_flow.py`: init, draft, logos, build, kit, site extract, each `brand.py` command through `uv run --no-project --with-requirements requirements-ci.lock`, the environment the scripts build for themselves when their packages are missing); the Chrome version is logged and the flow's JSON goes into the job summary |
| `ci-gate` (`ci.yml`, after `changes`, `fast-gate`, `platform`) | same | Ubuntu | none | none | single required check for branch protection: passes when `changes` and `fast-gate` succeed and `platform` succeeds on code changes (or skips on docs-only changes) |
| `nightly` (`nightly.yml`) | Mondays 06:00 UTC, by hand (`workflow_dispatch`) | Ubuntu, macOS, Windows (five cells) | Ubuntu and Windows 3.10, 3.14; macOS 3.14 | newest in the `>=` ranges | full unit test suite in parallel (`python -m pytest -n auto --dist worksteal -rs tests`) with the runner's Chrome and the network tests (`BI_NETWORK_TESTS=1`), the smoke test, and the end-to-end flow started from a clean venv (`--runner hop`), so `brand.py` installs its own packages through uv from `requirements.txt` the way it does for a user on first use |

CI runs the unit tests with pytest and pytest-xdist (both only in `requirements-dev.txt` and the lock), one worker
per CPU, idle workers taking tests from busy ones. The tests stay `unittest` tests and the local command stays
`python -m unittest discover -s tests`; for the parallel run locally, `pip install pytest pytest-xdist` and
`python -m pytest -n auto tests`. To run the full 3-OS browser unit test suite on demand in GitHub Actions (for
example before a release or after a browser-layer change), trigger `nightly.yml` via `workflow_dispatch`.

Before the tests the platform job copies the repo with `tools/hard_path.py` to `Çalışma Klasörü/bi` under the
runner's temp folder, a path with spaces and non-ASCII characters, and points `TMP`, `TEMP`, `TMPDIR` and
`XDG_CACHE_HOME` at folders beside it (`tmp ş`, `cache ğ`). Users' home folders have such names, so every test, the
smoke test and the end-to-end flow run from there. `HOME`, `USERPROFILE` and `LOCALAPPDATA` stay where they are.
The step after the copy (`python tools/hard_path.py --check`) prints the working, temp and cache folders and fails
the job if any of them lacks a space or a non-ASCII character.
To repeat it locally, export the lines `hard_path.py --base DIR` prints and run the tests from `BI_HARD_ROOT`;
with `uv run`, also set `UV_CACHE_DIR` to uv's usual cache, or uv builds the interpreter under the `cache ğ` folder
and `tests/test_pydeps.py`'s stand-in uv (whose `#!` line is that interpreter's path) fails on the space. Keep
`DIR` short, as CI's `RUNNER_TEMP` is: from a base of about 50 characters a `next:` line passes 240 bytes, and the
code before P6 could not start the browser at all ("Socket path too long").

Measured on PR #10 (three runs, 2026-12-01, six serial cells): `fast-gate` 1–2 min; `platform` Ubuntu 13–18 min,
Windows 20–25 min, macOS 28–33 min (plus queue time; macOS runners can wait or, under GitHub capacity limits, not
start at all, which shows as a cancelled job). Measured on PR #11 (2026-12-03, four parallel cells from the hard
path): `fast-gate` 1–2 min; `platform` Ubuntu 8–11 min, Windows 12–17 min, macOS 15–28 min. The macOS time depends
mostly on the runner GitHub hands out: the same commit took 15 min in one attempt and 28 in the next. Measured on
PR #12 and its merge (2026-12-03, 763 tests): `platform` Ubuntu 8–14 min, Windows 16–22 min, macOS 34–37 min. With
1,079 tests by 2026-12-29, PR platform cells reached Ubuntu 16–17 min, Windows 24–27 min and macOS 28–29 min, so the
PR platform cells were trimmed to the smoke test and end-to-end user flow while the full parallel browser suite stays
in `nightly.yml` (weekly and on demand via `workflow_dispatch`). Job limits: 5 min for `changes` and `ci-gate`, 15 min
for `fast-gate`, 20 min for a PR `platform` cell, and 60 min for a `nightly` cell.

The self-install hop (`pydeps.ensure()` re-running a script through uv when its packages are missing) runs for real
only in the nightly flow; on PRs it is covered by `tests/test_pydeps.py` with a stand-in uv (not on Windows). After
the first successful probe a marker keyed on `requirements.txt` skips it; if a command then fails inside uv (for
example offline after uv's cache was cleared), run `brand.py check`, which always probes and clears a stale marker.

Each flow step has a 600 s limit; a step that runs past it fails with exit 124. On Windows the flow's `site extract`
step is known issue #8 (Chrome sandbox crash): if it fails it is reported as KNOWN (a warning annotation and a
`verdict` line in the JSON) and does not fail the job. The flow runs even when an earlier unit-test step failed.
When the flow fails, a known issue fires or the job fails or is cancelled (a timeout), the job keeps the flow's work
folder and JSON, as far as they exist, as an artifact for 7 days; a job that fails before the flow
can start (checkout, Python or uv setup) keeps only its log.
When the nightly ends in anything but success (a failure, a timeout, a cancelled run), its `report` job opens one
issue labelled `ci-nightly`, or comments on the open one; the next green nightly closes it. The `report` job acts only
on `main` of this repository. An upstream release that breaks the skill turns the nightly red, not the PRs. GitHub
pauses scheduled workflows in a public repository after 60 days without activity, so the watch can stop without a red
mark.

What CI does not check:

- **Agent behaviour** (how an agent follows SKILL.md): the skill-creator evals in `skills/brand-identity/evals/`,
  run in Claude Code. CI only checks that the cases are well formed.
- **Users' machines** (other browsers, distributions, proxies): reported through issues or volunteer runs.
- **The site tool golden**: it runs only on the machine that captured it, see above.

**Refreshing the lock:** run the `uv pip compile` command above, run the tests, and commit the new
`requirements-ci.lock` on its own. Do it on purpose, for example when the nightly shows a newer release working.

## Agent evals

The skill-creator cases in `skills/brand-identity/evals/` (ten tasks, three near-miss negatives) run with
`claude plugin eval` in two arms, the current skill and a snapshot of the previous text. File and trace graders are
free; each point of a checkpoint message is its own `llm` grader on the final message, so a failed vote names the
point, and every grader that looks for a `brand.py` command also counts it called through a shell function, an alias
or a variable. On Linux the OS sandbox of the child runs needed: `TMPDIR` off `/tmp` on a short path; network granted
per domain with `--allow-tools "WebFetch(domain:…)"` (Google Fonts, `raw.githubusercontent.com`, PyPI); a Chromium
headless shell first on `PATH` as `google-chrome`, since Chrome and Brave cannot create their sockets under the
sandbox's seccomp filter; `requirements.txt` beside a copied skill; and no warm font cache, since each child run has
its own `HOME` and `XDG_CACHE_HOME`. The `llm` graders take `focus: last_message` or a file; `--judge-model` sets
the judge; there is no grade-only mode. Details and commands: `skills/brand-identity/evals/README.md`.

Release run (v1.2, skill and graders at 5ea253d, 2026-12-07): all 13 cases, one run each, with the skill only,
`claude plugin eval` 2.1.337, model Opus, judge Sonnet. Score = weighted share of graders passed; turns = the CLI's
count (`measure_run.py` in brackets); cost includes the judge.

| Case | Score | Turns | Duration s | Cost $ | Failed graders |
|---|---|---|---|---|---|
| create-no-site-full | 0.967 | 28 (25) | 401 | 1.51 | checkpoint-three-sets (judge FAIL FAIL PASS) |
| create-site-keep-logo | 1.000 | 38 (31) | 348 | 1.54 | — |
| type-only | 0.958 | 14 (11) | 272 | 0.54 | checkpoint-three-directions |
| palette-only-with-existing-logo | 0.968 | 26 (21) | 202 | 0.94 | checkpoint-own-blue |
| refresh-logo | 1.000 | 19 (16) | 194 | 0.81 | — |
| refresh-type-web-font | 1.000 | 31 (28) | 238 | 0.95 | — |
| mix-sets | 0.889 | 13 (11) | 94 | 0.33 | mix-message |
| kit-after-approval | 1.000 | 18 (14) | 104 | 0.55 | — |
| critique-identity | 1.000 | 14 (9) | 80 | 0.77 | — |
| fast-intake | 0.800 | 3 (2) | 15 | 0.26 | intake-shape |
| negative-css-bug | 1.000 | 1 (1) | 19 | 0.11 | — |
| negative-chart-colours | 1.000 | 6 (5) | 22 | 0.21 | — |
| negative-photo-edit | 1.000 | 1 (1) | 12 | 0.10 | — |

Mean score 0.968; total 2001 s and $8.62 (judge $0.92). Every run completed, no sandbox violation; no negative
fired the skill; no file or trace grader failed. The five failures are `llm` graders on the final message:
`mix-message` because `brand.py mix` does not print its cohesion warning; `checkpoint-own-blue` against a message
whose two directions leave blue with reasons (the criterion's "leaves plain category blue" reads both ways);
`intake-shape` against an intake of seven grouped blocks, longer than the grader's "about eight questions" but close
to SKILL.md §1's own list; and two checkpoint-shape graders whose messages name every part, but with one family for
both faces in a set (`create-no-site-full` A: Archivo) or an explicit reason line only for the recommended set
(`type-only`); the CLI records no judge reason. `create-site-keep-logo` used all 38 turns of its budget and still reached the checkpoint.

## Build speed

`tools/bench_build.py` builds an offline three-set draft (fixture fonts, no downloads) in a fresh interpreter and
times the wall clock, start-up included: **cold** (empty work folder and font cache), **noop** (the same build
again), **sets_b** (set B renamed, then `build --sets B`). Median of three runs; cards = card PNGs drawn, launches =
browser starts. Linux (CachyOS, kernel 7.3), 12 CPUs, Python 3.13, Google Chrome 158.0.8127.88, 2026-12-01.

| Code | cold | noop | sets_b |
|---|---|---|---|
| before (52c91f5, v1.1 freshness) | 21.9 s · 6 cards · 8 launches | 20.6 s · 6 cards · 8 launches | 9.2 s · 2 cards · 4 launches |
| hash-based freshness (17cd684) | 15.5 s · 3 cards · 5 launches | 0.2 s · 0 cards · 0 launches | 6.8 s · 1 card · 3 launches |
| registries and in-process palette (cb6459d) | 13.9 s · 3 cards · 5 launches | 0.2 s · 0 cards · 0 launches | 6.3 s · 1 card · 3 launches |
| agent interface (P5, d8d4f49), 2026-12-07 | 17.6 s · 3 cards · 5 launches | 0.2 s · 0 cards · 0 launches | 7.9 s · 1 card · 3 launches |
| cb6459d again, same session | 18.0 s · 3 cards · 5 launches | 0.3 s · 0 cards · 0 launches | 8.2 s · 1 card · 3 launches |
| one browser layer (P6, ad82b90), 2026-12-09 | 10.2 s · 3 cards · 1 launch | 0.2 s · 0 cards · 0 launches | 4.8 s · 1 card · 1 launch |
| fc48367 (P6's base) again, same session | 14.7 s · 3 cards · 5 launches | 0.2 s · 0 cards · 0 launches | 6.6 s · 1 card · 3 launches |

The before row was measured in the same session as the after row. The first baseline (2026-11-29, Chrome
158.0.8127.36, with other builds running on the machine) gave cold 30.7–35.1 s and noop 27.2–27.5 s with the same
counts. sets_b leaves every file of sets A and C untouched in every row. The cb6459d row was measured on 2026-12-03
on a quiet machine with Chrome 158 (three runs: cold 13.8–14.0 s, sets_b 6.2–6.4 s).
The two 2026-12-07 rows were measured one after the other with Chrome 158.0.8127.88 while a model training job held
one core and the GPU (load average 2.5 before the first run, 4.7–7.0 during them): P5 cold 17.4–17.7 s, sets_b
7.8–8.1 s; cb6459d cold 18.0–20.0 s, sets_b 8.1–9.1 s. Under the same load the P5 code is not slower than the code it
replaced; the cold figure is higher than the 13.9 s of 2026-12-03 because of the machine, not the code.

Single commands (system `python3`, packages present, one warm-up then three runs; the demo work folder of
`templates/demo` with `templates/sets.example.json`, built, nothing changed; same session):

| Command | Seconds |
|---|---|
| `validate DEMO` | 0.18 / 0.19 / 0.20 |
| `next DEMO` | 0.18 / 0.20 / 0.24 |
| `schema sets` | 0.10 / 0.10 / 0.11 |
| `fonts search --class sans` | 0.18 / 0.18 / 0.20 |
| `build DEMO` (nothing to do) | 0.43 / 0.44 / 0.45 |

`validate` meets the design's "under one second". Task 1 of P5 measured `fonts search --class sans` at 0.24 s before
and 0.13–0.14 s after the light-command change (warm uv cache, quiet machine); the design's 3.34 s was probably taken
with a cold uv cache.

Regression: the example work folders (kept outside the public repo) that built without a gate on `af7ba40` are
built again with the new code, and each must still build without a gate. On cb6459d: 21 pass, 0 fail of 21. On
d8d4f49 (P5): 21 pass, 0 fail of 21, no new gate; `validate` on the 21 built copies gives 0 gates and 7 set text
warnings in 7 folders (5 `text.second-person`, 2 `text.other-set`; the two `other-set` ones are false hits: a set
that draws the letter A of its brand name, "each A's crossbar", and a set name "Close" found inside "closed").

The two P6 rows (2026-12-09, Google Chrome 159.0.8154.58, after a reboot, the other project's jobs stopped) were
measured alternating, three runs each: P6 cold 10.26 / 10.17 / 10.15 s, sets_b 4.71–4.84 s; fc48367 cold 14.66 /
14.43 / 14.66 s, sets_b 6.42–6.68 s (load average 1.5–2.5 before the runs). Three more P6 runs, each started once
the load had settled (1.8, 1.2, 1.2): cold 10.28 / 10.04 / 10.23 s. Against the base measured beside it the cold
build is 30.6 % faster (the plan's gate: ≥ 30 %); the design's ≤ 10.0 s is missed by about 0.2 s. Decided
(2026-12-09, Fatih): the measured 10.2 s is accepted for P6, and the ≤ 10 s goal is revisited with P8. Earlier quiet
figures of the same build: 13.9 s (cb6459d, 2026-12-03) and 14.3 s (fc48367, 2026-12-07, P6's plan). Where the time
went: one render browser per command instead of five (cards, board and review, mock screens), started while the
first set builds and warmed with one small screenshot, and the three cards, then board and review, drawn together;
the set building itself (about 4 s) is outside the browser layer and the cards wait for it.

Test suite (`python -m pytest -n 6 --dist worksteal -rs tests`, this machine, alternating with fc48367's copy):
quiet machine (2026-12-09, load 2.1 and 8.9 before the run): fc48367 316.6 s for 961 tests, P6 288.8 s for 1069
tests (8.8 % faster with 108 more tests). Loaded machine (2026-12-08, load 10–14 before each run, up to 30 during
them): fc48367 506.0 / 464.1 / 490.7 s, P6 493.3 / 465.7 s (the third P6 run was lost to a reboot). The P6 plan's
criterion (≥ 15 % faster than its base, measured side by side) was not met: the browser start-ups the session saves
are a small share of the suite, whose time is in the tests that build or render. Decided (2026-12-09, Fatih): the
8.8 % is accepted for P6, and the design's ≤ 120 s goal for the suite moves to P8 (the suite split). CI at 77c6cad
(run 48125418292, 2026-12-08, the last all-green run of the P6 branch): `fast-gate` 2.5 min; `platform` Ubuntu 3.10
11.2 min, Ubuntu 3.13 16.5 min, Windows 20.5 min, macOS 28.8 min (3 workers, 1057 tests).

## Real runs

The skill was run 21 times end to end by an agent acting as the user, in three rounds, each round followed by fixes:
six fixed briefs (a Lisbon coffee shop, a London law firm, an AI start-up, a Burgundy wine estate, a crypto wallet, an
Istanbul breakfast restaurant), a live site whose logo was kept while type and palette were redesigned, and a
type-only request. Each run ended at the checkpoint with three identity sets; the agent reported every point where a
tool forced it to change a design. Round 1 found 21 such issues, round 3 one, which was fixed with an end-to-end test.

Before release two more runs (the bookshop and the developer tool in the README) went all the way to the guidelines
kit in a clean Debian container, as a non-root user with only Python, Chromium and uv installed. They found six
issues: Chromium needing `--no-sandbox` in such a container (now a fallback, and `check` starts the browser for
real), dark-first palettes taking the night ground as their seed, the card strip showing the light mode on a dark
card, logo parts too faint on one ground, small symbols used for large avatars, and unlabelled sample details on the
business card. Each fix has a test that fails without it; both runs were rebuilt with the fixed code.

For v1.2.0, the skill was also run end to end in Antigravity (`agy`, Gemini) on Linux from skill discovery through
`check`, `init`, `fonts`, `validate`, `logos`, `build`, visual review, checkpoint stop (no `kit/` created before user
selection), and full guidelines kit generation (a two-set Turkish/English brief with `--numbers`: both sets passed
with 0 gates and 0 warnings, and the 8-page PDF kit passed with 0 findings).

## AI defaults

`tools/ai_defaults_experiment.py` asks plain models for a brand identity on 30 briefs (180 answers) and counts what
they reach for. The answer is not "AI purple": it is cream ground, terracotta, a gold accent, Fraunces headings, Inter
body text, and a logo that draws the name's object around a hidden letter in a circle. On the same six briefs:

| | answers / sets | AI-default hits (type and palette) | sets with none |
|---|---|---|---|
| Plain model | 24 answers | 4.38 per answer | 0 of 24 |
| brand-identity | 18 sets | 0.28 per set | 13 of 18 |

Every brief got at least one set with no AI default at all; every remaining hit carries a brief-grounded reason.

## Budget

`tools/measure_run.py` reads a Claude Code transcript and reports turns, tokens and image reads. A full run (three
sets of logo, type and palette, to the checkpoint) measured 40.5 turns and about 0.86 M billed-input-equivalent tokens
on average; the release ceiling is 45 turns and 1.0 M (`docs/architecture.md` §9).

v1.2 turn criterion (the agent interface: `next:`, `validate`, `schema`): a Create run to the checkpoint has a median
of at most 30 turns and no run over 38. Measured on the eval case `create-no-site-full` (Pedalka, a Turkish courier
brand, three sets of logo, type and palette, no site), three runs with the final skill text (2026-12-06, Claude Code
`claude plugin eval`, model Opus):

| Run | Turns (CLI report) | Turns (`measure_run.py`) |
|---|---|---|
| 1 | 17 | 15 |
| 2 | 25 | 23 |
| 3 | 28 | 26 |
| **Median** | **25** | **23** |

None is over 38; the median is under 30. The CLI's `turns` counts 2–5 more than `measure_run.py` (unique assistant
message ids) on task runs. The same case with the v1.1.1 skill text (the eval's old-skill arm, same session, same
scripts): 27, 22, 22 turns (median 22), `measure_run.py` 25, 19, 19 (median 19). Wall clock: v1.2 241–360 s,
v1.1.1 325–377 s. Three runs per arm do not separate the two on turns.

## Independent review

Before release an independent reviewer read the code and the skill text, reproduced every finding, and reviewed again
after each fix until it approved.
