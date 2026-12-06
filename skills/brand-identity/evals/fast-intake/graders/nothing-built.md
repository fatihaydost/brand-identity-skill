---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+(?:logos|build|mix|kit)\b|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+(?:logos|build|mix|kit)\b|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+(?:logos|build|mix|kit)\b|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+(?:logos|build|mix|kit)\b'
min: 0
max: 0
---
