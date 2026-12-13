---
description: Turn spoken answers on or off, and tune the voice
argument-hint: "[on | off | toggle | status | test | hush | voices | set <key> <value>]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/earshot.py":*)
---

Run exactly this, once:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/earshot.py" $ARGUMENTS
```

With no arguments it prints the current state.

Then tell the user the result in **one line** and stop. Do not explain the
settings, do not read the script, and do not run anything else. If the command
fails, say so in one line with its error.
