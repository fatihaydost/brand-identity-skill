# How brand-identity is tested

## Code

- **765 unit tests** (`python -m unittest discover -s tests`, run in CI as described under [CI](#ci)). They include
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
  JSON captured from the `af7ba40` code (`tools/capture_site_golden.py`). They run only on the machine that captured them
  (`_meta.machine`, a salted hash of its machine id: fonts and rasteriser change the measurements, so CI skips) and
  with the same browser major version (Chrome 158); otherwise they skip with the reason in the message.
- **Smoke test** (`python tools/smoke_test.py`): every script runs end to end the way an agent calls it, every agent
  manifest carries the same version, no shipped script disables TLS or pipes a download into a shell, SKILL.md stays
  under 8 KB with a description under 600 characters, and each reference card stays under its byte cap.
- **Rendered-output probes**: every card, board and kit page is checked in the browser after it is drawn: fonts
  actually loaded (not a fallback), no clipped text, text contrast, logo size, logo contrast against its own ground,
  fonts embedded in the PDF.

## CI

Three layers, in `.github/workflows/`:

| Layer | When | Runners | Python | Dependencies | What runs |
|---|---|---|---|---|---|
| `fast-gate` (`ci.yml`) | every PR (a first-time contributor's after a maintainer approves the run), push to `main`, by hand | Ubuntu | 3.13 | locked | unit tests with the browser hidden (`BRAND_IDENTITY_BROWSER=none`, the browser tests skip), the smoke test with `claude plugin validate --strict`, the eval case check (`tools/check_eval_cases.py --scaffold`) |
| `platform (<os>, <python>)` (`ci.yml`, after the fast gate) | same | Ubuntu, macOS, Windows (four cells) | Ubuntu 3.10, 3.13; macOS and Windows 3.13 (3.10 there only in the nightly) | locked | from a copy of the repo on a hard path (below): all unit tests with the runner's Chrome, in parallel (`python -m pytest -n auto --dist worksteal -rs tests`, skip reasons in the log), the smoke test, the end-to-end user flow (`tools/e2e_user_flow.py`: init, draft, logos, build, kit, site extract, each `brand.py` command through `uv run --no-project --with-requirements requirements-ci.lock`, the environment the scripts build for themselves when their packages are missing); the Chrome version is logged and the flow's JSON goes into the job summary |
| `nightly` (`nightly.yml`) | Mondays 06:00 UTC, by hand | Ubuntu, macOS, Windows | 3.10, 3.14 | newest in the `>=` ranges | all unit tests with the network tests (`BI_NETWORK_TESTS=1`), the smoke test, the end-to-end flow started from a clean venv (`--runner hop`), so `brand.py` installs its own packages through uv from `requirements.txt` the way it does for a user on first use |

The platform job runs the unit tests with pytest and pytest-xdist (both only in `requirements-dev.txt` and the
lock), one worker per CPU, idle workers taking tests from busy ones. The tests stay `unittest` tests and the local
command stays `python -m unittest discover -s tests`; for the parallel run locally, `pip install pytest pytest-xdist`
and `python -m pytest -n auto tests`. The fast gate and the nightly keep `unittest`.

Before the tests the platform job copies the repo with `tools/hard_path.py` to `Çalışma Klasörü/bi` under the
runner's temp folder, a path with spaces and non-ASCII characters, and points `TMP`, `TEMP`, `TMPDIR` and
`XDG_CACHE_HOME` at folders beside it (`tmp ş`, `cache ğ`). Users' home folders have such names, so every test, the
smoke test and the end-to-end flow run from there. `HOME`, `USERPROFILE` and `LOCALAPPDATA` stay where they are.
The step after the copy (`python tools/hard_path.py --check`) prints the working, temp and cache folders and fails
the job if any of them lacks a space or a non-ASCII character.

Measured on PR #10 (three runs, 2026-12-01, six serial cells): `fast-gate` 1–2 min; `platform` Ubuntu 13–18 min,
Windows 20–25 min, macOS 28–33 min (plus queue time; macOS runners can wait or, under GitHub capacity limits, not
start at all, which shows as a cancelled job). Measured on PR #11 (2026-12-03, four parallel cells from the hard
path): `fast-gate` 1–2 min; `platform` Ubuntu 8–11 min, Windows 12–17 min, macOS 15–28 min. The macOS time depends
mostly on the runner GitHub hands out: the same commit took 15 min in one attempt and 28 in the next. Measured on
PR #12 and its merge (2026-12-03, 763 tests): `platform` Ubuntu 8–14 min, Windows 16–22 min, macOS 34–37 min. Job
limits: 15 min for the fast gate, 60 min for a platform cell (a guard against a hung job, set above the slowest
macOS run seen; it was 45 min until the macOS cell reached 37).

The self-install hop (`pydeps.ensure()` re-running a script through uv when its packages are missing) runs for real
only in the nightly flow; on PRs it is covered by `tests/test_pydeps.py` with a stand-in uv (not on Windows).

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

The before row was measured in the same session as the after row. The first baseline (2026-11-29, Chrome
158.0.8127.36, with other builds running on the machine) gave cold 30.7–35.1 s and noop 27.2–27.5 s with the same
counts. sets_b leaves every file of sets A and C untouched in every row. The cb6459d row was measured on 2026-12-03
on a quiet machine with Chrome 158 (three runs: cold 13.8–14.0 s, sets_b 6.2–6.4 s).

Regression: the example work folders (kept outside the public repo) that built without a gate on `af7ba40` are
built again with the new code, and each must still build without a gate. On cb6459d: 21 pass, 0 fail of 21.

≤ 10 s target: P6, parallel page rendering in one browser session.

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

## Independent review

Before release an independent reviewer read the code and the skill text, reproduced every finding, and reviewed again
after each fix until it approved.
