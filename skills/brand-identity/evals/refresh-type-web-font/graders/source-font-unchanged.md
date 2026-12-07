---
type: regex
pattern: '"type"\s*:\s*\{[^{}]*"source"\s*:\s*"[^"]*(?:source|site)/fonts/site-(?:body|heading)\.(?:woff2?|ttf|otf|ttc)"'
target: { source: file, path: 'brand-identity/larkpaper/sets/A/identity.json' }
---
