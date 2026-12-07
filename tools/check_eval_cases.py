#!/usr/bin/env python3
"""Check the eval case folders against skill-creator's references/schemas.md layout.

  python3 tools/check_eval_cases.py [EVALS_DIR] [--scaffold]

Every folder under EVALS_DIR (default skills/brand-identity/evals) is a case; files there (trigger-evals.json,
README.md) are not. Per case:
  name        ^[a-z][a-z0-9-]*$ and not a reserved word (results, mocks, node_modules, files, true, false, null)
  prompt.md   starts with a --- settings block, keys within tags/max_turns/timeout_seconds/allowed_tools, body not empty
  case.yaml   schema_version "1.1", name = folder name, expected_outcome filled
  graders/    at least one *.md, each with a --- block; type: llm needs a focus (trace, last_message,
              files or { source: file, path }) and weight: 1; a type: regex
              pattern must compile with Python's re; an input_match that names brand.py must be
              brand_call(<command>): the direct call or the call through a shell function, alias or variable
  scaffold    files/ needs context.scaffold_script: place-files.sh; a named scaffold_script must exist
--scaffold also runs each scaffold_script with bash in a temporary folder (60 s limit): the files on the prompt's
`Input files:` line must be placed there, and every `type: regex` grader with `target.source: file` whose path
does not start with brand-identity/ must match the placed file.
The settings blocks and case.yaml are read with a small parser for the YAML subset these files use (plain
`key: value`, `|` blocks, one nested level, `[a, b]` lists, `{ k: v }` maps, quoted values, integers,
true/false); no PyYAML.
Exit status: 0 = all cases ok, 1 = problems (one per line).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_EVALS = os.path.join(ROOT, "skills", "brand-identity", "evals")
CASE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
RESERVED = {"results", "mocks", "node_modules", "files", "true", "false", "null"}
SETTINGS = {"tags", "max_turns", "timeout_seconds", "allowed_tools"}
KEY = re.compile(r"^([A-Za-z_][\w-]*):(?:\s+(.*))?$")
BLOCK = re.compile(r"^---\n(.*?)^---[ \t]*$\n?(.*)", re.S | re.M)
REGEX_FLAGS = {"i": re.I, "m": re.M, "s": re.S, "x": re.X}
SCAFFOLD_TIMEOUT = 60  # seconds
BRAND_DIRECT = r"brand\.py\W{0,3}\s+"
CALL_SEP = r"(?:[;&|(\n]|\\n|\bdo|\bthen)\s*"
FUNCTION_FORM = r"|(\w+)\s*\(\)\s*\{"


def brand_call(command):
    r"""The input_match for one brand.py command (a regex for what follows the script, e.g. `kit\s+(?:…)A\b`).

    It accepts `…/brand.py <command>` and the three indirect forms agents write: a shell function
    `b(){ … brand.py "$@"; }; b <command>`, an alias `alias bi='… brand.py'; bi <command>` and a variable
    `B=…/brand.py; python3 $B <command>` (or `${B}`). The function or alias call must follow a command separator
    (`; & | (`, a newline, `do`, `then`). The CLI tests the pattern against the tool input, where a newline can be
    the two characters `\n`, hence `\\n` beside a real newline. `command` must hold no capturing group (the three
    forms refer back to groups 1-3)."""
    return (BRAND_DIRECT + command
            + FUNCTION_FORM + r"[^}]*brand\.py[^}]*\}[\s\S]*?" + CALL_SEP + r"\1\s+" + command
            + r"|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?" + CALL_SEP + r"\2\s+" + command
            + r"|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+" + command)


def brand_tail(pattern):
    """The command part of a brand_call() pattern, or None when the pattern is not brand_call(command)."""
    if not pattern.startswith(BRAND_DIRECT) or FUNCTION_FORM not in pattern:
        return None
    command = pattern[len(BRAND_DIRECT):pattern.index(FUNCTION_FORM)]
    return command if brand_call(command) == pattern else None


def split_items(text):
    """Split a flow list or map body on commas outside quotes and brackets."""
    items, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append(text[start:i])
            start = i + 1
    items.append(text[start:])
    return [item.strip() for item in items if item.strip()]


def scalar(text):
    """One YAML value from the subset: quoted string, [list], {map}, integer, true/false or plain string."""
    text = text.strip()
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return json.loads(text)
    if text.startswith("[") and text.endswith("]"):
        return [scalar(item) for item in split_items(text[1:-1])]
    if text.startswith("{") and text.endswith("}"):
        pairs = {}
        for item in split_items(text[1:-1]):
            key, sep, value = item.partition(":")
            if not sep:
                raise ValueError(f"no ':' in map item {item!r}")
            pairs[key.strip()] = scalar(value)
        return pairs
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if text in ("true", "false"):
        return text == "true"
    return text


def parse(text):
    """Parse the YAML subset of case.yaml and the --- settings blocks into a dict."""
    lines = text.splitlines()
    data, i = {}, 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = KEY.match(line)
        if not match:
            raise ValueError(f"unexpected line {line!r}")
        key, rest = match.group(1), (match.group(2) or "").strip()
        nested = []
        while i < len(lines) and (not lines[i].strip() or lines[i][:1] in " \t"):
            nested.append(lines[i])
            i += 1
        if rest == "|":
            indent = min((len(n) - len(n.lstrip()) for n in nested if n.strip()), default=0)
            data[key] = "\n".join(n[indent:] for n in nested).strip("\n") + "\n"
        elif rest:
            if any(n.strip() for n in nested):
                raise ValueError(f"indented lines after {key}: {rest}")
            data[key] = scalar(rest)
        elif any(n.strip() for n in nested):
            data[key] = parse("\n".join(n.strip() for n in nested))
        else:
            data[key] = None
    return data


def front(text):
    """(settings dict, body) of a file that starts with a --- block, or None without one."""
    match = BLOCK.match(text)
    if not match:
        return None
    return parse(match.group(1)), match.group(2)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def regex(settings):
    """The compiled pattern of a `type: regex` grader (re.error when Python cannot compile it)."""
    flags = 0
    for letter in str(settings.get("flags", "")):
        flags |= REGEX_FLAGS.get(letter, 0)
    return re.compile(str(settings.get("pattern", "")), flags)


def check_scaffold(case, script, body, graders):
    """Run the scaffold in a temporary folder; return problems with the files it places."""
    problems = []
    with tempfile.TemporaryDirectory() as work:
        try:
            run = subprocess.run(["bash", os.path.join(case, script)], cwd=work, capture_output=True, text=True,
                                 timeout=SCAFFOLD_TIMEOUT)
        except subprocess.TimeoutExpired:
            return [f"scaffold {script} timed out after {SCAFFOLD_TIMEOUT} s"]
        if run.returncode:
            return [f"scaffold {script} failed ({run.returncode}): {run.stderr.strip()}"]
        listed = re.search(r"^Input files: (.+)$", body, re.M)
        for name in (listed.group(1).split(",") if listed else []):
            if not os.path.isfile(os.path.join(work, name.strip())):
                problems.append(f"input file {name.strip()} not placed by {script}")
        for grader, settings in graders:
            target = settings.get("target")
            if settings.get("type") != "regex" or not isinstance(target, dict) or target.get("source") != "file":
                continue
            path = str(target.get("path", ""))
            if path.startswith("brand-identity/"):
                continue
            placed = os.path.join(work, path)
            if not os.path.isfile(placed):
                problems.append(f"graders/{grader}: regex target {path} not placed by {script}")
                continue
            found = regex(settings).search(read(placed)) is not None
            if found != (settings.get("match", "contains") != "not_contains"):
                problems.append(f"graders/{grader}: regex does not hold on the placed {path}")
    return problems


def check_case(case, scaffold):
    """Problems of one case folder, without the case-name prefix."""
    name = os.path.basename(case)
    problems = []
    if not CASE_NAME.match(name) or name in RESERVED:
        problems.append(f"bad case name {name!r}")

    body = ""
    prompt = os.path.join(case, "prompt.md")
    if not os.path.isfile(prompt):
        problems.append("prompt.md missing")
    else:
        try:
            parsed = front(read(prompt))
        except ValueError as exc:
            parsed = None
            problems.append(f"prompt.md settings block unreadable: {exc}")
        else:
            if parsed is None:
                problems.append("prompt.md has no --- settings block")
        if parsed is not None:
            settings, body = parsed
            unknown = sorted(set(settings) - SETTINGS)
            if unknown:
                problems.append(f"prompt.md has unknown settings: {', '.join(unknown)}")
            if not body.strip():
                problems.append("prompt.md has an empty prompt")

    meta = {}
    case_yaml = os.path.join(case, "case.yaml")
    if not os.path.isfile(case_yaml):
        problems.append("case.yaml missing")
    else:
        try:
            meta = parse(read(case_yaml))
        except ValueError as exc:
            problems.append(f"case.yaml unreadable: {exc}")
        if meta.get("schema_version") != "1.1":
            problems.append(f"case.yaml schema_version is {meta.get('schema_version')!r}, not '1.1'")
        if meta.get("name") != name:
            problems.append(f"case.yaml name {meta.get('name')!r} differs from the folder")
        outcome = meta.get("expected_outcome")
        if not isinstance(outcome, str) or not outcome.strip():
            problems.append("case.yaml has no expected_outcome")

    graders = []
    folder = os.path.join(case, "graders")
    files = sorted(f for f in os.listdir(folder) if f.endswith(".md")) if os.path.isdir(folder) else []
    if not files:
        problems.append("no graders/*.md")
    for grader in files:
        try:
            parsed = front(read(os.path.join(folder, grader)))
        except ValueError as exc:
            problems.append(f"graders/{grader}: block unreadable: {exc}")
            continue
        if parsed is None:
            problems.append(f"graders/{grader}: no --- block")
            continue
        settings = parsed[0]
        if settings.get("type") == "regex":
            try:
                regex(settings)
            except re.error as exc:
                problems.append(f"graders/{grader}: regex pattern does not compile: {exc}")
                continue
        graders.append((grader, settings))
        for match in (settings.get("input_match"), (settings.get("before") or {}).get("input_match"),
                      (settings.get("after") or {}).get("input_match")):
            if isinstance(match, str) and re.search(r"brand\W{0,4}py", match) and brand_tail(match) is None:
                problems.append(f"graders/{grader}: a brand.py input_match must accept the function, alias and "
                                "variable call forms (brand_call in tools/check_eval_cases.py)")
        if settings.get("type") == "llm" and (not llm_focus_ok(settings.get("focus")) or settings.get("weight") != 1):
            problems.append(f"graders/{grader}: llm block needs a focus ({' | '.join(LLM_FOCUS)} | "
                            "{ source: file, path: … }) and weight: 1")

    context = meta.get("context")
    script = context.get("scaffold_script") if isinstance(context, dict) else None
    if os.path.isdir(os.path.join(case, "files")) and script != "place-files.sh":
        problems.append("files/ needs context.scaffold_script: place-files.sh")
    if script and not os.path.isfile(os.path.join(case, script)):
        problems.append(f"scaffold_script {script} not found")
    elif script and scaffold:
        problems.extend(check_scaffold(case, script, body, graders))
    return problems


LLM_FOCUS = ("trace", "last_message", "files")


def llm_focus_ok(focus):
    """The focus values `claude plugin eval` takes for an llm grader: a named source or one file of the run."""
    if isinstance(focus, dict):
        return focus.get("source") == "file" and isinstance(focus.get("path"), str) and bool(focus["path"]) \
            and set(focus) == {"source", "path"}
    return focus in LLM_FOCUS


def check(evals_dir, scaffold=False):
    """Problem lines for every case folder in evals_dir; an empty list means clean."""
    problems = []
    for name in sorted(os.listdir(evals_dir)):
        case = os.path.join(evals_dir, name)
        if os.path.isdir(case):
            problems.extend(f"{name}: {line}" for line in check_case(case, scaffold))
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("evals_dir", nargs="?", default=DEFAULT_EVALS)
    parser.add_argument("--scaffold", action="store_true", help="run each scaffold_script and check what it places")
    args = parser.parse_args(argv)
    problems = check(args.evals_dir, args.scaffold)
    if problems:
        print("\n".join(problems))
        return 1
    cases = sum(os.path.isdir(os.path.join(args.evals_dir, name)) for name in os.listdir(args.evals_dir))
    print(f"{cases} cases ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
