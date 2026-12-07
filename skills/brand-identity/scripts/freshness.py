"""Freshness by content: an output is stale when the hash of its real inputs changed, not when a file is newer.

Hashes are sha256 hex digests. The tool fingerprint covers the skill's own code, templates, text and the bundled data
the build reads and the installed versions of the font/outline packages, so an upgrade redraws what it could change. A cache file is rewritten only when its JSON content changed (stdlib only).
"""
import functools
import hashlib
import importlib.metadata
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
DATE_SENTINEL = "00 XXX 0000"  # stands in for today's date in hashed HTML: a new day alone redraws nothing
MISSING = b"<missing>"
_SKIP_DIRS = ("__pycache__",)
DEPENDENCIES = ("fonttools", "uharfbuzz", "skia-pathops")  # requirements.txt: their output shapes fonts and logos


def _dependency_version(name):
    """Installed version of a distribution, or "missing"."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "missing"


def sha_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha_json(obj) -> str:
    return sha_text(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def _file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest().encode()


def sha_files(paths: list) -> str:
    """The bytes of each file in order; a missing (or None) path counts as a "<missing>" mark."""
    h = hashlib.sha256()
    for p in paths:
        try:
            h.update(_file_digest(p) if p else MISSING)
        except OSError:
            h.update(MISSING)
        h.update(b"\n")
    return h.hexdigest()


@functools.lru_cache(maxsize=None)
def tool_fingerprint() -> str:
    """Relative path + bytes of every file under scripts/, templates/, assets/i18n/, assets/fonts/ and of
    assets/ai-defaults.json and assets/languages.json.gz, sorted (assets/library/ is left out: the build does not
    read it). Bytecode caches, dotfiles and editor backups (`*~`) are left out: they come and go without the source
    changing. Then the installed versions of DEPENDENCIES ("missing" when not installed), so upgrading one of them
    rebuilds the sets once. Computed once per process."""
    files = []
    for top in ("scripts", "templates", os.path.join("assets", "i18n"), os.path.join("assets", "fonts")):
        for root, dirs, names in os.walk(os.path.join(SKILL, top)):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            files += [os.path.join(root, n) for n in names
                      if not (n.endswith((".pyc", "~")) or n.startswith("."))]
    files += [os.path.join(SKILL, "assets", n) for n in ("ai-defaults.json", "languages.json.gz")]
    rels = sorted(os.path.relpath(p, SKILL).replace(os.sep, "/") for p in files)
    h = hashlib.sha256()
    for rel in rels:
        h.update(rel.encode("utf-8") + b"\0")
        try:
            h.update(_file_digest(os.path.join(SKILL, rel)))
        except OSError:
            h.update(MISSING)
        h.update(b"\n")
    for name in DEPENDENCIES:
        h.update(f"dependency:{name}\0{_dependency_version(name)}\n".encode("utf-8"))
    return h.hexdigest()


def read_cache(path):
    """The JSON content of a cache file, or None when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def write_if_changed(path, data) -> bool:
    """Write data as JSON (atomically) unless the file already holds the same JSON. True when written."""
    if read_cache(path) == json.loads(json.dumps(data)):
        return False
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:  # the same bytes on every OS
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)
    return True
