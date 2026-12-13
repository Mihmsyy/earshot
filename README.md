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

The stock voices are the old ones. macOS has far better free voices that `say`
will use once downloaded: **System Settings → Accessibility → Spoken Content →
System Voice → Manage Voices**, then pick an *Enhanced* or *Premium* English
voice. Point earshot at it with `earshot set voice "<name>"` — `earshot voices`
lists what you actually have.

## Known limits

- macOS only; `say` has no Linux or Windows equivalent here.
- You hear the last message, so an answer delivered entirely as a code block or
  a table has nothing left to say and stays silent.
- `max_chars` truncates rather than summarises. A 3,000-word answer is not
  something you want read to you anyway.

## License

MIT
