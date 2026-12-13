# earshot

Hear Claude Code. When a turn ends, earshot reads the answer out loud; when you
start typing again, it stops mid-sentence.

This repository is both the plugin and its marketplace: `.claude-plugin/marketplace.json`
at the root lists the one plugin under `plugins/earshot`.

**macOS only.** It drives the built-in `say` command and needs nothing installed.

## The other half is already built in

earshot only handles Claude talking to *you*. For you talking to Claude, Claude
Code already ships voice dictation — no plugin required:

```
/voice          # enable it (or set voice.enabled in ~/.claude/settings.json)
```

Then **hold Space** in the chat input, talk, and release. Space collides with
typing, so rebind it in `~/.claude/keybindings.json`:

```json
{
  "$schema": "https://www.schemastore.org/claude-code-keybindings.json",
  "bindings": [
    { "context": "Chat", "bindings": { "space": null, "meta+k": "voice:pushToTalk" } }
  ]
}
```

Together: hold ⌘K to talk, release, and listen to the answer.

## Install

```
claude plugin marketplace add Mihmsyy/earshot
claude plugin install earshot
```

It installs **off**. Switch it on:

```
/earshot on
```

`/earshot` on its own prints the current state. Also `off`, `toggle`, `status`,
`hush`, `test`, `voices`, and `set <key> <value>`.

Toggling through a slash command costs a model turn. For an instant switch, put
the script on your `PATH`:

```
ln -s ~/.claude/plugins/cache/earshot/earshot/*/scripts/earshot.py ~/.local/bin/earshot
earshot toggle
```

## How it works

| Hook | Does |
| --- | --- |
| `Stop` | Reads the last prose message from the session transcript, strips it down to speech, spawns `say` detached, and exits. |
| `UserPromptSubmit` | Kills that `say` so it never talks over your next prompt. |
| `SessionEnd` | Same, on the way out. |

It speaks the **final message of a turn**, not a running narration — you hear
the conclusion, not every tool call. Subagent output is skipped, and each
message is spoken once even if the turn ends twice.

What gets stripped before speaking: fenced and indented code, tables, link URLs,
headings, bullets, emphasis markers, emoji. Long absolute paths shrink to their
basename, `snake_case` becomes two words, `->` becomes "then", and bare list
items gain a full stop so `say` pauses between them.

Nothing here can break a session. No hook reads, approves or alters a tool call,
and every one exits 0 even when it fails. Failures land in `~/.earshot/earshot.log`.

## Settings

`~/.earshot/config.json`, written by `earshot set`:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Master switch. |
| `voice` | system voice | A name from `earshot voices`. |
| `rate` | `190` | Words per minute. |
| `max_chars` | `700` | Stop after this much, at a sentence boundary. |
| `skip_code` | `true` | Drop code blocks rather than read them. |
| `shorten_paths` | `true` | `/Users/me/src/thing.py` → "thing.py". |

```
earshot set voice Samantha
earshot set rate 215
earshot set max_chars 400
```

## Make it sound less like 2005

The voices macOS ships with are the old compact ones. The good ones are a
download, and they are large — that size is where the naturalness lives.

**System Settings → Accessibility → Spoken Content**, then the
**System speech voice** popup → **Manage Voices…** at the *bottom of the
popup*, under the installed voices rather than beside them. Expand English and
tick one. On macOS 26 that pane also opens directly:

```
open "x-apple.systempreferences:com.apple.Accessibility-Settings.extension?spokenContent"
```

Worth having, for English: **Ava** (479 MB, en-US female) or **Tom** (411 MB,
en-US male) are the premium tier and the best `say` can do. Serena, Oliver and
Kate (133-204 MB) cover en-GB; Allison (99 MB) is a lighter en-US option.

Then point earshot at it:

```
earshot voices                      # * marks the one in use
earshot set voice "Ava (Premium)"   # pasting the locale too is fine
```

A downloaded voice appears alongside the compact one of the same name — `Ava`
and `Ava (Premium)` are both listed, and only the second is the new one.

earshot checks the name against the installed voices and suggests near misses,
because `say` does not: hand it a voice it has never heard of and it exits 0,
silently substituting your system voice. Nothing tells you the setting was
ignored, so a typo costs you an afternoon.

Siri's voices are not available to `say` at all, so Ava is the ceiling here.
Past that you would be replacing `say` with a local neural engine.

## Known limits

- macOS only; `say` has no Linux or Windows equivalent here.
- You hear the last message, so an answer delivered entirely as a code block or
  a table has nothing left to say and stays silent.
- `max_chars` truncates rather than summarises. A 3,000-word answer is not
  something you want read to you anyway.

## License

MIT
