---
type: regex
pattern: '"(?:mechanism|differs_by|concept)"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b(?:[Yy]ou|[Yy]ours?|[Yy]ourself|[Ww]e|[Oo]urs?|[Uu]s|[Ll]et[\x27’]s)\b|\b[Ss]ets?\s+[A-Z]\b|(?<![\w\x27’-])[A-Z][\x27’]s\s+set\b|\b(?:[Aa]s in|[Uu]nlike|[Tt]han|vs\.?|versus)\s+[A-Z](?![\w\x27’-]))'
target: { source: file, path: 'brand-identity/pedalka/sets.json' }
match: 'not_contains'
---
