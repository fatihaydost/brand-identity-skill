"""The target registry: the outputs a chosen set is turned into, and the paths each one owns.

A target (the kit's pages, fonts.md, tokens, logo files, or one registered later) is a TargetSpec. kit_build runs
the kit-phase targets in registration order and keeps one manifest record per target, so a target whose inputs and
files are unchanged is not built again while another one is. The "build" phase is reserved: no target runs in it
yet. A built-in's build hook imports kit_build when it is called, so importing this module loads the standard
library only. See docs/architecture.md section 4.7.

Public API: PHASES, TargetSpec, register, unregister, get, names, owns.
"""
import fnmatch
import re
from dataclasses import dataclass
from typing import Callable

__all__ = ["PHASES", "TargetSpec", "register", "unregister", "get", "names", "owns"]

PHASES = ("build", "kit")  # "build" is reserved: no target runs in it yet
_NAME = re.compile(r"^[a-z][a-z0-9-]*$")


@dataclass(frozen=True, eq=False)
class TargetSpec:
    name: str                               # ^[a-z][a-z0-9-]*$
    phase: str = "kit"
    outputs: tuple = ()                     # what it may write, relative to kit/<SET>/: "pages/" (a tree),
                                            # "fonts.md" (a root file) or "*-guidelines.pdf" (fnmatch, root file)
    requires: tuple = ()                    # component names that must be present: a system component when
                                            # its name is in Kit.system, any other when Kit.has(name)
    build: Callable | None = None           # (k: Kit, kit_dir: str, ctx: dict) -> dict (result keys, "findings",
                                            #  optional "failed": True = never counts as fresh)
    inputs_sha: Callable | None = None      # (set_dir, full, scale) -> str; None = kit_build.inputs_sha


_REGISTRY = {}  # name -> spec, in registration order


def register(spec):
    """Add spec to the registry and return it. ValueError: bad name, duplicate, unknown phase."""
    if not isinstance(spec.name, str) or not _NAME.match(spec.name):
        raise ValueError(f"target name {spec.name!r} must match {_NAME.pattern}")
    if spec.name in _REGISTRY:
        raise ValueError(f"target {spec.name!r} is already registered")
    if spec.phase not in PHASES:
        raise ValueError(f"target {spec.name!r}: phase must be one of {', '.join(PHASES)}")
    _REGISTRY[spec.name] = spec
    return spec


def unregister(name):
    """Remove a registered target. KeyError: unknown; ValueError: a built-in."""
    if name not in _REGISTRY:
        raise KeyError(name)
    if name in _BUILTINS:
        raise ValueError(f"target {name!r} is built in and cannot be unregistered")
    del _REGISTRY[name]


def get(name):
    """The spec of a registered target. KeyError: unknown."""
    return _REGISTRY[name]


def names(phase="kit"):
    """Registered target names of one phase in registration order."""
    return tuple(n for n, s in _REGISTRY.items() if s.phase == phase)


def owns(spec, rel):
    """Whether a POSIX path relative to the kit folder is one of spec's outputs: a file under one of its trees
    ("pages/") or a root file matching one of its names or patterns."""
    for out in spec.outputs:
        if out.endswith("/"):
            if rel.startswith(out) and len(rel) > len(out):
                return True
        elif "/" not in rel and fnmatch.fnmatchcase(rel, out):
            return True
    return False


# ---------------------------------------------------------------- built-ins

def _build_pages(k, kit_dir, ctx):
    import kit_build
    return kit_build.target_pages(k, kit_dir, ctx)


def _build_fonts(k, kit_dir, ctx):
    import kit_build
    return kit_build.target_fonts(k, kit_dir, ctx)


def _build_tokens(k, kit_dir, ctx):
    import kit_build
    return kit_build.target_tokens(k, kit_dir, ctx)


def _build_logo(k, kit_dir, ctx):
    import kit_build
    return kit_build.target_logo(k, kit_dir, ctx)


register(TargetSpec(name="pages", outputs=("pages/", "*-guidelines.pdf"), build=_build_pages))
register(TargetSpec(name="fonts", outputs=("fonts.md",), build=_build_fonts))
register(TargetSpec(name="tokens", outputs=("tokens/",), build=_build_tokens))
register(TargetSpec(name="logo", outputs=("logo/",), build=_build_logo))
_BUILTINS = frozenset(_REGISTRY)
