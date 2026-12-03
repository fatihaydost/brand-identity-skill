"""Test helpers for the component registry: register a fake component (and its i18n labels) for one block.

    with fake_components.registered(fake_components.SWATCHBOOK):
        ...   # "swatchbook" is a set-stage component; its labels resolve in English
"""
import contextlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "skills", "brand-identity", "scripts"))

import components  # noqa: E402
import i18nlib  # noqa: E402

SWATCHBOOK = components.ComponentSpec(name="swatchbook", identity_keys=("swatchbook",))
# labels a fake component brings when registered() is given none
LABELS = {"swatchbook": {"comp.swatchbook": "Swatchbook", "board.col.swatchbook": "Swatchbook",
                         "check.swatchbook": "Swatchbook"}}


@contextlib.contextmanager
def registered(*specs, labels=None):
    """Register specs and add labels ({i18n key: text}) to the English catalogue; undo both on exit. Without
    labels, each spec's entry in LABELS is used."""
    if labels is None:
        labels = {k: v for s in specs for k, v in LABELS.get(s.name, {}).items()}
    en = i18nlib.catalogue("en")
    added_labels = [k for k in labels if k not in en]
    done = []
    try:
        for spec in specs:
            components.register(spec)
            done.append(spec.name)
        for k in added_labels:
            en[k] = labels[k]
        yield
    finally:
        for k in added_labels:
            en.pop(k, None)
        for name in reversed(done):
            components.unregister(name)
