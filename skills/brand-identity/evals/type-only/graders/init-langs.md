---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+init\b[^;&|]*--langs[= ]\W?(?=[a-zA-Z,_-]*\bde\b)(?=[a-zA-Z,_-]*\btr\b)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+init\b[^;&|]*--langs[= ]\W?(?=[a-zA-Z,_-]*\bde\b)(?=[a-zA-Z,_-]*\btr\b)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+init\b[^;&|]*--langs[= ]\W?(?=[a-zA-Z,_-]*\bde\b)(?=[a-zA-Z,_-]*\btr\b)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+init\b[^;&|]*--langs[= ]\W?(?=[a-zA-Z,_-]*\bde\b)(?=[a-zA-Z,_-]*\btr\b)'
min: 1
---
