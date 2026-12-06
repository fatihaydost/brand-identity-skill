---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+init\b(?=[^;&|]*--state[= ]\W?type=refresh)(?=[^;&|]*--source[= ]\W?type=)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+init\b(?=[^;&|]*--state[= ]\W?type=refresh)(?=[^;&|]*--source[= ]\W?type=)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+init\b(?=[^;&|]*--state[= ]\W?type=refresh)(?=[^;&|]*--source[= ]\W?type=)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+init\b(?=[^;&|]*--state[= ]\W?type=refresh)(?=[^;&|]*--source[= ]\W?type=)'
min: 1
---
