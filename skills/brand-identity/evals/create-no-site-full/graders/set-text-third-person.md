---
type: regex
pattern: '"(?:mechanism|differs_by|concept)"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b(?:[Yy]ou|[Yy]ours?|[Yy]ourself|[Ww]e|[Oo]urs?|[Uu]s|[Ll]et[\x27’]s)\b|\b[Ss]ets?\s+[A-Z]\b|(?<![\w\x27’-])(?:[A-F][\x27’]s\b|[B-F](?![\w\x27’-])|A(?=\s*[,.;:)]))|\b(?:as in|like|unlike|than|from|with|and|or|vs\.?|versus)\s+A\b(?![\x27’-]|\s+[a-z]))'
target: { source: file, path: 'brand-identity/pedalka/sets.json' }
match: 'not_contains'
---
