#!/usr/bin/env bash
# Seeds the run workspace with the skill's own demo work folder (no copy here, so it cannot drift from the skill).
set -eu
skill="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p brand-identity/ferrow
cp -R "$skill/templates/demo/." brand-identity/ferrow/
cp "$skill/templates/sets.example.json" brand-identity/ferrow/sets.json
