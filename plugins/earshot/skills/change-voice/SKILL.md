---
name: change-voice
description: >-
  Change how earshot sounds when the user asks in natural language: a
  different voice, gender, accent (British/American/etc.), a faster or
  slower speed, or switching between the macOS "say" voice and the Kokoro
  neural engine. Use for requests like "give me a British man", "make it
  slower", "switch back to the Mac voice", "sound American", or "use the
  other engine".
---

# Changing earshot's voice

If `earshot` is on PATH, run it directly. If `command -v earshot` finds nothing,
the plugin copy always works and takes the same arguments:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/earshot.py" status
```

Every command below is written as `earshot <args>`; substitute that form if needed.

## Step 1 — check which engine is active

`earshot status` prints `engine say` or `engine kokoro` plus the live
voice/rate (or voice/speed). **Check this before changing anything** — the
two engines have separate, non-overlapping settings:

| Setting | Affects | Ignored by |
|---|---|---|
| `voice` | `say` only | `kokoro` |
| `rate` (words per minute) | `say` only | `kokoro` |
| `kokoro_voice` | `kokoro` only | `say` |
| `kokoro_speed` (multiplier, e.g. `1.2`) | `kokoro` only | `say` |

Setting `kokoro_voice` while `engine` is `say` changes nothing audible. If the
request needs a Kokoro voice (any accent/gender change below) but `status`
shows `engine say`, also run `earshot set engine kokoro` and say you did.

To go back to the macOS voice ("the Mac voice", "the system voice"), run
`earshot set engine say`.

## Step 2 — Kokoro voice names

Kokoro names follow `<lang><gender>_<name>`:

- 1st letter (language): `a`=American English, `b`=British English, `e`=Spanish,
  `f`=French, `h`=Hindi, `i`=Italian, `j`=Japanese, `p`=Brazilian Portuguese,
  `z`=Mandarin Chinese
- 2nd letter (gender): `f`=female, `m`=male

So `bm_george` is a British man, `af_heart` is an American woman. Full English
set (confirmed via `earshot kokoro-voices`):

- American female: `af_alloy af_aoede af_bella af_heart af_jessica af_kore
  af_nicole af_nova af_river af_sarah af_sky`
- American male: `am_adam am_echo am_eric am_fenrir am_liam am_michael
  am_onyx am_puck am_santa`
- British female: `bf_alice bf_emma bf_isabella bf_lily`
- British male: `bm_daniel bm_fable bm_george bm_lewis`

Set one with `earshot set kokoro_voice bm_george`. Don't invent a name that
isn't in this list or in `earshot kokoro-voices` output — ask or re-check
instead of guessing.

## Step 3 — decision table

| User asks for... | Run |
|---|---|
| A British man | `earshot set engine kokoro` (if not already) + `earshot set kokoro_voice bm_george` (or `bm_daniel`/`bm_fable`/`bm_lewis`) |
| A British woman | ...+ `earshot set kokoro_voice bf_emma` (or `bf_alice`/`bf_isabella`/`bf_lily`) |
| An American man/woman | ...+ `earshot set kokoro_voice am_adam` / `af_heart` (or any other `am_`/`af_` name) |
| A different gender, same accent, on Kokoro | keep the first letter, swap `f`<->`m`, e.g. `bf_emma` -> `bm_george` |
| Faster/slower, engine is `kokoro` | `earshot set kokoro_speed 1.3` (multiplier; `1.0` is normal, no unit) |
| Faster/slower, engine is `say` | `earshot set rate 220` (words per minute; default is `190`) |
| "Switch to the neural/Kokoro voice" | `earshot set engine kokoro` (if not installed, it will say so — see Step 4) |
| "Switch back to the Mac voice" / "the system voice" | `earshot set engine say` |
| A specific macOS voice by name | `earshot voices` to list installed ones, then `earshot set voice "<name>"` |
| "Back to the default voice" on `say` | `earshot set voice default` (clears it; `""`, `none`, `system` also work) |

## Step 4 — commands validate; report failures, don't retry blindly

- `earshot set kokoro_voice <name>` rejects a name not in the real 54-voice
  list and prints close suggestions.
- `earshot set voice <name>` validates against installed macOS voices
  (`say -v ?`), tolerates a pasted locale suffix, and prints "did you mean"
  suggestions on failure.
- `earshot set engine kokoro` fails if Kokoro isn't installed (tells you to
  run `earshot install-kokoro`).

If a `set` exits non-zero, report what it said rather than guessing another
name.

Other commands that exist: `earshot on|off|toggle`, `earshot hush`,
`earshot test [text]`, `earshot voices [locale-filter]`,
`earshot kokoro-voices`, `earshot install-kokoro`.
