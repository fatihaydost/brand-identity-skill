"""The component registry: which components an identity set is made of, and the hooks each one brings.

A component (logo, type, palette, or one registered later) is a ComponentSpec. The contract (identitylib), the init
command (brand.py), the findings text (i18nlib), the presentation (presentlib) and the pipeline read the component
names from here instead of a fixed list. Hooks are plain callables; a built-in's hooks import their module when they
are called, so importing this module loads the standard library only. See docs/architecture.md section 4.8.

Public API: STAGES, RESERVED, ComponentSpec, BuildCtx, register, unregister, get, names, ordered, finding_components.
"""
import re
from dataclasses import dataclass, field
from typing import Callable

__all__ = ["STAGES", "RESERVED", "ComponentSpec", "BuildCtx", "register", "unregister", "get", "names", "ordered",
           "finding_components"]

STAGES = ("set", "system")
RESERVED = ("cohesion", "card", "kit", "site")  # finding components that are not registry components
SURFACES = ("build", "check", "kit")
_NAME = re.compile(r"^[a-z][a-z0-9-]*$")


@dataclass(frozen=True, eq=False)
class ComponentSpec:
    name: str                                   # ^[a-z][a-z0-9-]*$, not in RESERVED
    stage: str = "set"                          # "set": lives before the pick (sets.json, card, table, kit)
                                                # "system": after the pick (kit pages and targets only)
    modes: tuple = ("new", "refresh", "keep", "none")
    identity_keys: tuple = ()                   # sets.json identity keys the component owns (mix copies them)
    entry_keys: tuple = ()                      # sets.json entry keys it owns (mix copies them)
    rank: dict = field(default_factory=dict)    # {"build" | "check" | "kit": int}; missing = 100 + registration index
    validate: Callable | None = None            # (data: dict, need) -> None
    sync: Callable | None = None                # (entry: dict, rec: dict, write: bool) -> None
    build: Callable | None = None               # (ctx: BuildCtx) -> list[finding]
    present: Callable | None = None             # (k: kit_build.Kit) -> bool
    card_block: Callable | None = None          # (info: dict, tr) -> str (HTML)
    table_cell: Callable | None = None          # (info: dict, t) -> str
    table_cell_html: Callable | None = None     # (info: dict, t) -> str (HTML)
    kit_pages: Callable | None = None           # (k, full: bool) -> list[tuple[str, Callable]]
    load: Callable | None = None                # system stage: (set_dir: str) -> object | None


@dataclass
class BuildCtx:
    """What a build hook gets for one set (pipeline.build_set); hooks may fill palette and rec["palette"]."""
    work: str
    set_dir: str
    ident: dict                                 # the merged identity in memory (written by the pipeline)
    entry: dict | None                          # the set's sets.json entry
    brief: dict
    rec: dict                                   # the draft_sync record of the set
    palette: dict | None = None                 # the built palette, once the palette hook ran


_REGISTRY = {}  # name -> spec, in registration order


def register(spec):
    """Add spec to the registry and return it. ValueError: bad or reserved name, duplicate, unknown stage."""
    if not isinstance(spec.name, str) or not _NAME.match(spec.name):
        raise ValueError(f"component name {spec.name!r} must match {_NAME.pattern}")
    if spec.name in RESERVED:
        raise ValueError(f"component name {spec.name!r} is reserved ({', '.join(RESERVED)})")
    if spec.name in _REGISTRY:
        raise ValueError(f"component {spec.name!r} is already registered")
    if spec.stage not in STAGES:
        raise ValueError(f"component {spec.name!r}: stage must be one of {', '.join(STAGES)}")
    _REGISTRY[spec.name] = spec
    return spec


def unregister(name):
    """Remove a registered component. KeyError: unknown; ValueError: a built-in."""
    if name not in _REGISTRY:
        raise KeyError(name)
    if name in _BUILTINS:
        raise ValueError(f"component {name!r} is built in and cannot be unregistered")
    del _REGISTRY[name]


def get(name):
    """The spec of a registered component. KeyError: unknown."""
    return _REGISTRY[name]


def names(stage="set"):
    """Registered component names of one stage in registration order; stage=None gives every stage."""
    return tuple(n for n, s in _REGISTRY.items() if stage is None or s.stage == stage)


def ordered(surface, stage="set"):
    """Specs of one stage sorted by their rank on a surface (build, check, kit); an unranked component comes
    after the ranked built-ins, in registration order."""
    if surface not in SURFACES:
        raise ValueError(f"surface must be one of {', '.join(SURFACES)}")
    specs = list(_REGISTRY.values())
    keyed = [(s.rank.get(surface, 100 + i), i, s) for i, s in enumerate(specs)
             if stage is None or s.stage == stage]
    return [s for _r, _i, s in sorted(keyed, key=lambda x: x[:2])]


def finding_components():
    """Every value a finding's component may take: the registered components, then the reserved ones."""
    return names(None) + RESERVED


# ---------------------------------------------------------------- built-ins

def _validate_logo(data, need):
    import identitylib
    identitylib.validate_logo(data, need)


def _sync_logo(entry, rec, write):
    import draft_sync
    draft_sync.sync_logo(entry, rec, write)


def _build_palette(ctx):
    import pipeline
    return pipeline.build_palette_component(ctx)


def _build_type(ctx):
    import pipeline
    return pipeline.build_type_component(ctx)


def _build_logo(ctx):
    import pipeline
    return pipeline.build_logo_component(ctx)


def _validate_type(data, need):
    import identitylib
    identitylib.validate_type(data, need)


def _validate_palette(data, need):
    import identitylib
    identitylib.validate_palette_ref(data, need)


def _present_logo(k):
    import kit_build
    return kit_build.has_logo(k)


def _present_type(k):
    import kit_build
    return kit_build.has_type(k)


def _present_palette(k):
    import kit_build
    return kit_build.has_palette(k)


def _cell_logo(info, t):
    import identity_board
    return identity_board.cell_logo(info, t)


def _cell_type(info, t):
    import identity_board
    return identity_board.cell_type(info, t)


def _cell_palette(info, t):
    import identity_board
    return identity_board.cell_palette(info, t)


def _cell_palette_html(info, t):
    import identity_board
    return identity_board.cell_palette_html(info, t)


def _logo_pages(k, full):
    import kit_build
    return kit_build.logo_pages(k, full)


def _type_pages(k, full):
    import kit_build
    return kit_build.type_pages(k, full)


def _palette_pages(k, full):
    import kit_build
    return kit_build.palette_pages(k, full)


register(ComponentSpec(name="logo", identity_keys=("logo",),
                       entry_keys=("symbol_svg", "symbol_small_svg", "wordmark_detail_svg", "app_icon_svg",
                                   "misuse_svgs"),
                       rank={"build": 30, "check": 20, "kit": 10}, validate=_validate_logo, sync=_sync_logo,
                       build=_build_logo, present=_present_logo, table_cell=_cell_logo, kit_pages=_logo_pages))
register(ComponentSpec(name="type", identity_keys=("type",), rank={"build": 20, "check": 10, "kit": 30},
                       validate=_validate_type, build=_build_type, present=_present_type, table_cell=_cell_type,
                       kit_pages=_type_pages))
register(ComponentSpec(name="palette", identity_keys=("palette_build",), entry_keys=("palette",),
                       rank={"build": 10, "check": 30, "kit": 20}, validate=_validate_palette,
                       build=_build_palette, present=_present_palette, table_cell=_cell_palette,
                       table_cell_html=_cell_palette_html, kit_pages=_palette_pages))
_BUILTINS = frozenset(_REGISTRY)
