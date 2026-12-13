# earshot

Hear Claude Code. When a turn ends, earshot reads the answer out loud; when you
start typing again, it stops mid-sentence.

This repository is both the plugin and its marketplace: `.claude-plugin/marketplace.json`
at the root lists the one plugin under `plugins/earshot`.

**macOS only**, and it runs on the `python3` macOS ships (3.9) as well as a
newer one. Out of the box it drives the built-in `say` command and needs
nothing installed. For a voice worth listening to, switch the engine to
[Kokoro](#a-voice-worth-listening-to): local, neural, offline, free.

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

A long answer is cut at `max_chars` by default. Three ways to handle one:

```
earshot brief     # cut at max_chars (default)
earshot summary   # the lead sentence of each paragraph, under max_chars
earshot full      # speak the whole thing
```

Heard the short version and want the rest? `earshot again` re-speaks the last
answer in full, whatever mode you are in. It is the natural companion to a
hotkey (see below).

`summary` is extractive -- no model, no latency, no cost. It takes each
paragraph's first sentence, in order, and fills with second sentences while
they fit, leaning on the fact that a paragraph usually states its point before
supporting it. `max_chars` is kept whichever mode you are in.

The plugin also ships a **change-voice** skill, so in any session you can just
ask -- "give me a British man, a bit slower" -- and Claude knows the voice
codes and which engine they apply to.

Toggling through a slash command costs a model turn. For an instant switch, put
the script on your `PATH`:

```
ln -s ~/.claude/plugins/cache/earshot/earshot/*/scripts/earshot.py ~/.local/bin/earshot
earshot toggle
```

## How it works

| Hook | Does |
| --- | --- |
| `Stop` | Takes the finished message from the hook payload (falling back to the transcript), strips it down to speech, spawns the engine detached, and exits. |
| `UserPromptSubmit` | Kills that `say` so it never talks over your next prompt. |
| `SessionEnd` | Same, on the way out. |
| `PostToolUse` | With `narrate` on, speaks the aside before a tool call. Off by default. |

It speaks the **final message of a turn**, not a running narration — you hear
the conclusion, not every tool call. A turn includes all of Claude's tool
calls, so a long one is silent for minutes and then speaks. If you would
rather hear progress, `earshot narrate on` also speaks the short aside before
each tool call ("Now the core script."); `earshot narrate off` returns to the
answer only. Subagent output is skipped, and each
message is spoken once even if the turn ends twice.

What gets stripped before speaking: fenced and indented code, tables, link URLs,
headings, bullets, emphasis markers, emoji. Long absolute paths shrink to their
basename, `snake_case` becomes two words, `->` becomes "then", and bare list
items gain a full stop so `say` pauses between them.

Nothing here can break a session. No hook reads, approves or alters a tool call,
and every one exits 0 even when it fails. Failures land in `~/.earshot/earshot.log`.

## A hotkey to shut it up

Submitting a new prompt stops the speech, and `earshot hush` stops it from any
terminal. Neither helps when the voice is reading a wall of text at you and
the terminal is not focused.

Claude Code cannot bind this: `keybindings.json` maps keys to a fixed set of
built-in actions, and there is no action that runs a command. macOS can, and
the result is better anyway -- it works whatever has focus:

1. **Shortcuts.app** -> new shortcut -> add a **Run Shell Script** action
2. Script -- absolute paths, no `$HOME`, and `EARSHOT_HOME` spelled out:

```sh
EARSHOT_HOME="/Users/YOU/.earshot" \
  /usr/bin/python3 "/Users/YOU/.claude/plugins/cache/earshot/earshot/0.1.0/scripts/earshot.py" hush
```

3. **Shortcut Details** -> **Add Keyboard Shortcut** -> pick one, e.g. `^⌥⌘H`

Shortcuts runs the script through a background runner that is not you: `$HOME`
comes out as `/var/root`, so `$HOME/.local/bin/earshot` is not found and, worse,
earshot would look for its config and its pid file in `/var/root/.earshot` and
quietly report that nothing was playing. Hence both paths in full.

One global key, instant silence, no dependencies.

A second shortcut earns its own key -- `again`, to hear the last answer in
full after a summary:

```sh
EARSHOT_HOME="/Users/YOU/.earshot" \
  /usr/bin/python3 "/Users/YOU/Code/earshot/plugins/earshot/scripts/earshot.py" again
```

Bind that to `^⌥⌘R` and the pair reads as: `H` to shut up, `R` to hear it
properly.

**Shortcuts runs these as root**, not as you. That is why both paths are
spelled out above, and it has one consequence worth knowing: audio started by
a hotkey is root-owned, so `earshot hush` typed in your terminal cannot signal
it. Use the hush *hotkey* to stop something a hotkey started -- root to root.
earshot now says so instead of claiming it stopped.

The same applies to earshot's own `UserPromptSubmit` hook, which runs as you:
it cannot interrupt a root-owned replay, so that audio plays over the next
answer. If this bothers you, drive the hotkeys with [`skhd`](https://github.com/koekeishiya/skhd)
instead -- it runs as a user LaunchAgent, so everything stays yours.

## Settings

`~/.earshot/config.json`, written by `earshot set`:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Master switch. |
| `engine` | `say` | `say` or `kokoro`. |
| `voice` | system voice | A name from `earshot voices`. |
| `rate` | `190` | Words per minute. |
| `max_chars` | `700` | Stop after this much, at a sentence boundary. |
| `long` | `trim` | Past `max_chars`: `trim`, `summary`, or `full`. |
| `truncate` | `true` | Legacy; `false` still reads as `"long": "full"`. |
| `narrate` | `false` | Also speak the mid-turn asides. |
| `narrate_chars` | `200` | Asides are cut shorter than answers. |
| `skip_code` | `true` | Drop code blocks rather than read them. |
| `shorten_paths` | `true` | `/Users/me/src/thing.py` → "thing.py". |
| `kokoro_voice` | `af_heart` | One of 54; `earshot kokoro-voices`. |
| `kokoro_speed` | `1.0` | Multiplier, not wpm. |
| `wait_secs` | `4.0` | Transcript-fallback poll budget; unused when the payload carries the message. |

```
earshot set voice Samantha
earshot set rate 215
earshot set max_chars 400
```

## A voice worth listening to

`say` is 2005. [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) is an
82M-parameter neural model that runs locally on ONNX — no account, no API key,
no network, nothing metered.

```
earshot install-kokoro      # venv + 340 MB model, one time
earshot set engine kokoro
earshot test
```

54 voices (`earshot kokoro-voices`); `af_heart` is the default and a good one.
`earshot set kokoro_voice am_puck`, `earshot set kokoro_speed 1.15`.

It costs about 1.6 seconds before audio starts — 0.6s to load the model, 1s to
synthesise a few sentences — against roughly zero for `say`. Worth it.

The installer builds its own venv under `~/.earshot/kokoro-venv` because
onnxruntime has no wheel for every Python version, and the one running the hook
is not something earshot gets to choose. It tries 3.14 down to 3.11 and keeps
the first that can install onnxruntime. If Kokoro is selected but any piece is
missing, earshot logs that and falls back to `say` rather than going silent.

## Still want the Apple voices?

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
  something you want read to you anyway -- `earshot summary` or `earshot full`
  if you disagree.
- With `narrate` on, the **first aside of a turn is usually dropped**: the
  transcript has not been written by the time the first tool call ends, and by
  the second one a newer aside has replaced it. Later asides are spoken, and
  they are current rather than lagging.
- The last answer is kept as plain text in `~/.earshot/last-answer.txt` so
  `again` has something to replay. Delete it whenever; it is rewritten on the
  next answer.
- `debug` logs the whole hook payload, which includes the full text of the
  answer, to `~/.earshot/earshot.log`. Fine for a session; off by default.

## License

MIT
