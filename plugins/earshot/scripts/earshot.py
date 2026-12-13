#!/usr/bin/env python3
"""earshot - speak Claude Code's answers out loud.

One file, two jobs:

  hooks   speak-hook / hush-hook  are wired to Stop and UserPromptSubmit.
  cli     on / off / toggle / again / narrate / full / brief / summary /
          status /
          voices /
          set / test
          are for humans.

State lives in ~/.earshot (override with EARSHOT_HOME).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("EARSHOT_HOME") or Path.home() / ".earshot")
CONFIG = HOME / "config.json"
PIDFILE = HOME / "speaking.pid"
LASTFILE = HOME / "last-spoken"
NARRATED = HOME / "last-narrated"
LASTTEXT = HOME / "last-text"
LASTANSWER = HOME / "last-answer.txt"
LOGFILE = HOME / "earshot.log"

DEFAULTS = {
    "enabled": False,
    "voice": None,          # None = system voice; see `earshot voices`
    "rate": 190,            # words per minute
    "max_chars": 700,       # stop speaking past this, at a sentence boundary
    "narrate": False,       # also speak the mid-turn preambles
    "narrate_chars": 200,   # they are asides; keep them short
    "long": "trim",         # what to do past max_chars: trim / full / summary
    "truncate": True,       # legacy: false still means "long": "full"
    "shorten_paths": True,  # /Users/me/src/thing.py -> "thing.py"
    "skip_code": True,      # drop fenced blocks instead of reading them
    "engine": "say",        # "say" (macOS built-in) or "kokoro" (local neural)
    "kokoro_voice": "af_heart",
    "kokoro_speed": 1.0,
    "wait_secs": 4.0,       # how long to wait for the final message to land
    "debug": False,         # log the raw hook payload
}

BOOLS = {"enabled", "shorten_paths", "skip_code", "debug", "truncate", "narrate"}
INTS = {"rate", "max_chars", "narrate_chars"}
FLOATS = {"wait_secs", "kokoro_speed"}
ENGINES = ("say", "kokoro")
LONG_MODES = ("trim", "full", "summary")
TRUTHY = ("1", "true", "yes", "on")
FALSEY = ("0", "false", "no", "off")


# ---------------------------------------------------------------- config

def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG.read_text()))
    except Exception:
        pass
    return cfg


def save(cfg: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    tmp.replace(CONFIG)


def log(msg: str) -> None:
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        if LOGFILE.exists() and LOGFILE.stat().st_size > 64_000:
            LOGFILE.write_text("")
        with LOGFILE.open("a") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


# ---------------------------------------------------- text -> speakable

FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
INDENTED_BLOCK = re.compile(r"(?m)^(?: {4,}|\t)\S.*$")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
BARE_URL = re.compile(r"\b(?:https?://|www\.)\S+")
TABLE_ROW = re.compile(r"(?m)^\s*\|.*$")
RULE = re.compile(r"(?m)^\s*(?:[-*_]\s*){3,}$")
HEADING = re.compile(r"(?m)^\s{0,3}#{1,6}\s*")
BULLET = re.compile(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+")
QUOTE = re.compile(r"(?m)^\s*>\s?")
EMPHASIS = re.compile(r"(\*\*|\*|~~|`)")
UNDERSCORE = re.compile(r"(?<=\w)_(?=\w)")
ABS_PATH = re.compile(r"(?:~|/[\w.\-]+)(?:/[\w.\-]+){2,}")
ARROW = re.compile(r"\s*(?:->|=>|\u2192|\u21d2|\u27a1)\s*")
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF←-⇿⬀-⯿️]"
)
WS = re.compile(r"[ \t]+")
BLANKS = re.compile(r"\n{3,}")


def clean(text: str, cfg: dict) -> str:
    """Turn a markdown answer into something that is bearable to listen to."""
    t = text
    t = HTML_COMMENT.sub(" ", t)
    if cfg.get("skip_code", True):
        t = FENCE.sub(" ", t)
        t = INDENTED_BLOCK.sub(" ", t)
    else:
        t = t.replace("```", " ")
    t = MD_LINK.sub(r"\1", t)
    t = BARE_URL.sub("link", t)
    t = TABLE_ROW.sub(" ", t)
    t = RULE.sub(" ", t)
    t = HEADING.sub("", t)
    t = QUOTE.sub("", t)
    t = BULLET.sub("", t)
    t = EMPHASIS.sub("", t)
    t = UNDERSCORE.sub(" ", t)
    t = ARROW.sub(", then ", t)
    if cfg.get("shorten_paths", True):
        t = ABS_PATH.sub(lambda m: m.group(0).rsplit("/", 1)[-1], t)
    t = EMOJI.sub(" ", t)
    t = WS.sub(" ", t)
    t = BLANKS.sub("\n\n", t)
    t = "\n".join(punctuate(line) for line in t.splitlines())
    return t.strip()


def punctuate(line: str) -> str:
    """Headings and list items arrive bare; say needs a stop to breathe on."""
    line = line.strip()
    if line and line[-1] not in ".!?:;,\u2014":
        return line + "."
    return line


def trim(text: str, limit: int) -> str:
    """Cut to `limit`, preferring a sentence end, then a word end."""
    if limit <= 0 or len(text) <= limit:
        return text
    head = text[:limit]
    for end in (". ", "! ", "? ", ".\n", "\n\n"):
        cut = head.rfind(end)
        if cut > limit * 0.4:
            return head[: cut + 1].strip()
    cut = head.rfind(" ")
    return (head[:cut] if cut > 0 else head).strip()


SENTENCE = re.compile(r"(?<=[.!?])\s+")


def sentences(block: str) -> list[str]:
    return [s for s in SENTENCE.split(block.strip()) if s.strip()]


def summarize(text: str, limit: int) -> str:
    """The lead sentence of each paragraph, in order, then fill.

    Extractive on purpose: no model, no latency, no cost. It leans on the
    shape these answers already have -- a paragraph states its point first
    and then supports it -- so the first sentence of each is usually the
    whole argument in outline.
    """
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return ""
    per_block = [sentences(b) for b in blocks]

    picked = [b[0] for b in per_block if b]
    out = " ".join(picked)
    if limit <= 0 or len(out) >= limit * 0.6:
        return trim(out, limit)

    # Room to spare: add each paragraph's next sentence, still in order, until
    # one more would not fit. A summary that stops short of the budget is just
    # a worse summary.
    depth = 1
    while depth < max(len(b) for b in per_block):
        grown = []
        for block in per_block:
            grown.extend(block[: depth + 1])
        candidate = " ".join(grown)
        if len(candidate) > limit:
            break
        out, depth = candidate, depth + 1
    return trim(out, limit)


def long_mode(cfg: dict) -> str:
    mode = str(cfg.get("long") or "trim").lower()
    if mode not in LONG_MODES:
        mode = "trim"
    # A config written before `long` existed only says truncate: false.
    if mode == "trim" and not cfg.get("truncate", True):
        return "full"
    return mode


def for_speech(text: str, cfg: dict) -> str:
    mode = long_mode(cfg)
    limit = int(cfg.get("max_chars") or 0)
    if mode == "full":
        return text
    if mode == "summary" and limit and len(text) > limit:
        return summarize(text, limit)
    return trim(text, limit)


# ------------------------------------------------------------ transcript

TAIL_BYTES = 1_000_000


def tail_records(path: Path) -> list[dict]:
    """Parse the end of the transcript. A long session's head cannot hold the
    answer we want, and re-reading megabytes every 100ms would be rude."""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - TAIL_BYTES))
            blob = fh.read()
    except Exception as exc:
        log(f"transcript unreadable: {exc}")
        return []
    lines = blob.decode("utf-8", "replace").splitlines()
    if size > TAIL_BYTES and lines:
        lines = lines[1:]  # first line is probably cut in half
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def pick_answer(rows: list[dict]) -> tuple[str, str] | None:
    """The message that ended this turn: an `end_turn` assistant record with
    prose, after the last user record. `tool_use` records carry the mid-turn
    preambles ("Let me check that"), which are not what you want read aloud.

    Searching only after the last user record is what keeps a previous turn's
    answer out of range. If the tail window is too small to hold that record,
    fall back to the whole window and lean on the spoken-once check instead.
    """
    for rec in reversed(rows[turn_start(rows):]):
        if rec.get("type") != "assistant" or rec.get("isSidechain"):
            continue
        msg = rec.get("message") or {}
        if msg.get("stop_reason") != "end_turn":
            continue
        blocks = msg.get("content") or []
        if not isinstance(blocks, list):
            continue
        parts = [
            b.get("text", "")
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip()
        ]
        if parts:
            return rec.get("uuid") or "", "\n\n".join(parts)
    return None


def digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def mark(path: Path, value: str) -> None:
    if not value:
        return
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    except Exception as exc:
        log(f"could not write {path.name}: {exc}")


def marked(path: Path) -> str:
    try:
        return path.read_text().strip()
    except Exception:
        return ""


def is_prompt(rec: dict) -> bool:
    """A real user prompt, not a tool result.

    Every tool call is followed by a `type: "user"` record carrying a
    tool_result block, so "the last user record" lands after the most recent
    tool call -- past the aside that preceded it. Only a record whose content
    is plain text is where the turn actually began.
    """
    if rec.get("type") != "user":
        return False
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    if isinstance(content, list):
        return not any(
            isinstance(b, dict) and b.get("type") == "tool_result" for b in content
        )
    return False


def turn_start(rows: list[dict]) -> int:
    start = 0
    for i, rec in enumerate(rows):
        if is_prompt(rec):
            start = i + 1
    return start


def pick_narration(rows: list[dict]) -> tuple[str, str] | None:
    """The newest mid-turn aside: an assistant record whose stop_reason is
    `tool_use` but which still carries prose. That is the "Now the core
    script." that precedes a tool call -- the opposite of what pick_answer
    wants, and the only running commentary available while a turn is still
    going."""
    for rec in reversed(rows[turn_start(rows):]):
        if rec.get("type") != "assistant" or rec.get("isSidechain"):
            continue
        msg = rec.get("message") or {}
        if msg.get("stop_reason") != "tool_use":
            continue
        blocks = msg.get("content") or []
        if not isinstance(blocks, list):
            continue
        parts = [
            b.get("text", "")
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip()
        ]
        if parts:
            return rec.get("uuid") or "", "\n\n".join(parts)
    return None


def final_answer(path: str, wait_secs: float, spoken: str) -> tuple[str, str] | None:
    """Wait for this turn's answer to reach the transcript.

    The Stop hook can run before the writer has flushed the message that
    ended the turn, so a single read gets whatever was there a moment ago —
    which is the *previous* answer. Poll instead, and if nothing new arrives
    stay quiet rather than repeat something already said.
    """
    target = Path(path)
    deadline = time.monotonic() + max(0.0, wait_secs)
    while True:
        found = pick_answer(tail_records(target))
        if found and found[0] != spoken:
            return found
        if time.monotonic() >= deadline:
            if found:
                log("no new answer in the transcript; staying quiet")
            return None
        time.sleep(0.1)


# ----------------------------------------------------------------- speech

KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")


def kokoro_paths() -> tuple[Path, Path, list[Path]]:
    """(venv python, helper script, missing pieces)."""
    python = HOME / "kokoro-venv" / "bin" / "python"
    helper = Path(__file__).resolve().parent / "kokoro_say.py"
    missing = [p for p in (python, helper) if not p.exists()]
    missing += [HOME / f for f in KOKORO_FILES if not (HOME / f).exists()]
    return python, helper, missing


def say_command(cfg: dict) -> tuple[list[str], dict]:
    cmd = ["say"]
    if cfg.get("voice"):
        cmd += ["-v", str(cfg["voice"])]
    if cfg.get("rate"):
        cmd += ["-r", str(cfg["rate"])]
    return cmd, {}


def engine_command(cfg: dict) -> tuple[list[str], dict]:
    """The process to pipe text into, falling back to `say` if Kokoro is
    configured but not actually installed. Speaking in the wrong voice beats
    silence, and the log says which happened."""
    if (cfg.get("engine") or "say") != "kokoro":
        return say_command(cfg)

    python, helper, missing = kokoro_paths()
    if missing:
        log("kokoro not ready (" + ", ".join(p.name for p in missing) + "); using say")
        return say_command(cfg)

    env = {
        "EARSHOT_HOME": str(HOME),
        "EARSHOT_KOKORO_VOICE": str(cfg.get("kokoro_voice") or "af_heart"),
        "EARSHOT_KOKORO_SPEED": str(cfg.get("kokoro_speed") or 1.0),
    }
    return [str(python), str(helper)], env


def speak(text: str, cfg: dict) -> None:
    cmd, extra_env = engine_command(cfg)
    env = {**os.environ, **extra_env} if extra_env else None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # outlive this hook, and be our own group
            env=env,
        )
    except FileNotFoundError:
        log(f"cannot run {cmd[0]!r}")
        return
    try:
        proc.stdin.write(text.encode())
        proc.stdin.close()
    except Exception as exc:
        log(f"could not feed say: {exc}")
        return
    HOME.mkdir(parents=True, exist_ok=True)
    PIDFILE.write_text(str(proc.pid))


def hush() -> bool:
    """Stop whatever we started, and nothing else.

    Kokoro synthesises in one process and plays in a child `afplay`, so
    signalling the pid alone leaves the audio running. Everything we spawn is
    its own session leader, so its pgid equals its pid -- which both lets us
    kill the children and proves the pid is still ours and not some unrelated
    process that has since inherited the number.
    """
    try:
        pid = int(PIDFILE.read_text().strip())
    except Exception:
        return False
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "pgid="],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        pgid = int(out) if out else -1
    except Exception:
        pgid = -1
    if pgid != pid:
        PIDFILE.unlink(missing_ok=True)
        return False
    try:
        os.killpg(pgid, signal.SIGTERM)
    except Exception:
        pass
    PIDFILE.unlink(missing_ok=True)
    return True


# ----------------------------------------------------------------- voices

LOCALE = re.compile(r"\s+[a-z]{2}(?:[_-][A-Za-z]{2,})?$")


def installed_voices() -> list[tuple[str, str]]:
    """(name, locale) for every voice `say` can actually use."""
    try:
        out = subprocess.run(
            ["say", "-v", "?"], capture_output=True, text=True, timeout=15
        ).stdout
    except Exception as exc:
        log(f"could not list voices: {exc}")
        return []
    voices = []
    for line in out.splitlines():
        line = line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        match = LOCALE.search(line)
        if not match:
            continue
        voices.append((line[: match.start()].strip(), match.group(0).strip()))
    return voices


def resolve_voice(wanted: str) -> tuple[str | None, list[str]]:
    """Canonical name for `wanted`, or None plus some suggestions.

    Tolerates a whole line pasted out of `earshot voices`, locale and all,
    because that is the obvious thing to do and it used to fail silently.
    """
    wanted = " ".join(wanted.split())
    stripped = LOCALE.sub("", wanted).strip()
    names = [n for n, _ in installed_voices()]
    if not names:
        return wanted, []  # cannot check; take it on trust
    for candidate in (wanted, stripped):
        for name in names:
            if name.lower() == candidate.lower():
                return name, []
    needle = stripped.split("(")[0].strip().lower()
    close = [n for n in names if needle and (needle in n.lower() or n.lower() in needle)]
    if not close:
        close = difflib.get_close_matches(stripped, names, n=5, cutoff=0.6)
    return None, close


# ------------------------------------------------------------ kokoro setup

MODEL_BASE = ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
              "model-files-v1.0")
PYTHON_CANDIDATES = ("python3.14", "python3.13", "python3.12", "python3.11", "python3")


def kokoro_voices() -> list[str]:
    python, _, missing = kokoro_paths()
    if missing:
        return []
    code = ("from kokoro_onnx import Kokoro;"
            f"print(' '.join(sorted(Kokoro(r'{HOME}/kokoro-v1.0.onnx',"
            f"r'{HOME}/voices-v1.0.bin').get_voices())))")
    try:
        out = subprocess.run([str(python), "-c", code], capture_output=True,
                             text=True, timeout=120)
        return out.stdout.split()
    except Exception as exc:
        log(f"could not list kokoro voices: {exc}")
        return []


def install_kokoro() -> int:
    """Build the venv and fetch the model. onnxruntime has no wheel for every
    Python, so try the versions that tend to, newest first."""
    HOME.mkdir(parents=True, exist_ok=True)
    venv = HOME / "kokoro-venv"
    python = venv / "bin" / "python"

    if not python.exists():
        for name in PYTHON_CANDIDATES:
            exe = shutil.which(name)
            if not exe:
                continue
            print(f"trying {name}...")
            subprocess.run([exe, "-m", "venv", str(venv)], check=False)
            if not python.exists():
                continue
            got = subprocess.run(
                [str(python), "-m", "pip", "install", "-q", "kokoro-onnx", "soundfile"],
                check=False,
            )
            if got.returncode == 0:
                break
            print(f"  {name} cannot install onnxruntime; trying the next")
            shutil.rmtree(venv, ignore_errors=True)
        else:
            print("no usable Python found. Install one, e.g. `brew install python@3.12`",
                  file=sys.stderr)
            return 1

    for name in KOKORO_FILES:
        target = HOME / name
        if target.exists() and target.stat().st_size > 1_000_000:
            print(f"{name} already here")
            continue
        print(f"downloading {name} (this is the big one)...")
        rc = subprocess.run(
            ["curl", "-fL", "--progress-bar", "-C", "-", "-o", str(target),
             f"{MODEL_BASE}/{name}"],
            check=False,
        ).returncode
        if rc != 0:
            print(f"download of {name} failed", file=sys.stderr)
            return 1

    missing = kokoro_paths()[2]
    if missing:
        print("still missing: " + ", ".join(p.name for p in missing), file=sys.stderr)
        return 1
    print("kokoro ready. Switch to it with: earshot set engine kokoro")
    return 0


# ------------------------------------------------------------------ hooks

def hook_input() -> dict:
    try:
        raw = sys.stdin.read()
    except Exception:
        return {}
    try:
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {}


def speak_hook() -> int:
    cfg = load()
    if not cfg.get("enabled"):
        return 0
    data = hook_input()
    if cfg.get("debug"):
        log(f"Stop payload: {json.dumps(data)[:2000]}")
    path = data.get("transcript_path")
    if not path:
        log("Stop hook had no transcript_path")
        return 0

    # The payload carries the finished message itself, which is both exact and
    # already flushed -- no waiting on the transcript writer, no guessing which
    # record ended the turn. Older builds may not send it, so the poll stays as
    # a fallback rather than being deleted.
    raw = (data.get("last_assistant_message") or "").strip()
    if raw:
        uuid = data.get("prompt_id") or digest(raw)
    else:
        found = final_answer(path, float(cfg.get("wait_secs") or 0), marked(LASTFILE))
        if not found:
            return 0
        uuid, raw = found

    if uuid and marked(LASTFILE) == uuid:
        return 0

    cleaned = clean(raw, cfg)
    text = for_speech(cleaned, cfg)
    if not text:
        return 0
    # Keep the answer as it was before summary or trim reduced it: `again`
    # exists for the moment you hear the short version and want the rest.
    mark(LASTANSWER, cleaned)

    hush()  # never stack two voices
    speak(text, cfg)
    mark(LASTFILE, uuid)
    mark(LASTTEXT, digest(text))
    log(f"spoke {len(text)} chars")
    return 0


def narrate_hook() -> int:
    """Speak the preamble before a tool call, so a long turn is not silent.

    Runs after every tool call, so it never polls: if the newest aside is one
    already spoken, say nothing and get out of the way.
    """
    cfg = load()
    if cfg.get("debug"):
        log(f"narrate-hook invoked (enabled={cfg.get('enabled')}, "
            f"narrate={cfg.get('narrate')})")
    if not cfg.get("enabled") or not cfg.get("narrate"):
        return 0
    data = hook_input()
    if cfg.get("debug"):
        log(f"narrate-hook payload keys={sorted(data)}")
    path = data.get("transcript_path")
    if not path:
        return 0

    found = pick_narration(tail_records(Path(path)))
    if not found:
        if cfg.get("debug"):
            log("narrate-hook found no mid-turn aside")
        return 0
    uuid, raw = found

    if marked(NARRATED) == uuid:
        return 0

    text = trim(clean(raw, cfg), int(cfg.get("narrate_chars") or 0))
    if not text or digest(text) == marked(LASTTEXT):
        return 0

    hush()
    speak(text, cfg)
    mark(NARRATED, uuid)
    log(f"narrated {len(text)} chars")
    return 0


def hush_hook() -> int:
    if load().get("enabled"):
        hush()
    return 0


# -------------------------------------------------------------------- cli

def show(cfg: dict) -> None:
    state = "on" if cfg.get("enabled") else "off"
    engine = cfg.get("engine") or "say"
    print(f"earshot is {state}")
    print(f"  engine       {engine}" + ("  (not installed)" if engine == "kokoro"
                                        and kokoro_paths()[2] else ""))
    if engine == "kokoro":
        print(f"  voice        {cfg.get('kokoro_voice')} @ {cfg.get('kokoro_speed')}x")
    else:
        print(f"  voice        {cfg.get('voice') or '(system default)'}")
        print(f"  rate         {cfg.get('rate')} wpm")
    mode = long_mode(cfg)
    limit = cfg.get("max_chars")
    print("  long answers " + {
        "trim": f"BRIEF (cut at {limit} chars)",
        "full": f"FULL (spoken whole; {limit} saved)",
        "summary": f"SUMMARY (lead sentences, under {limit} chars)",
    }[mode])
    print(f"  narrate      {'on' if cfg.get('narrate') else 'off'}"
          + (f" (<= {cfg.get('narrate_chars')} chars)" if cfg.get("narrate") else ""))
    print(f"  skip_code    {cfg.get('skip_code')}")
    print(f"  shorten_paths {cfg.get('shorten_paths')}")
    print(f"  config       {CONFIG}")


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    rest = argv[1:]

    if cmd == "speak-hook":
        return speak_hook()
    if cmd == "hush-hook":
        return hush_hook()
    if cmd == "narrate-hook":
        return narrate_hook()

    cfg = load()

    if cmd in ("on", "off", "toggle"):
        cfg["enabled"] = (cmd == "on") if cmd != "toggle" else not cfg.get("enabled")
        save(cfg)
        print(f"earshot is {'on' if cfg['enabled'] else 'off'}")
        if not cfg["enabled"]:
            hush()
        return 0

    if cmd == "narrate":
        if rest and rest[0].lower() in TRUTHY + FALSEY:
            cfg["narrate"] = rest[0].lower() in TRUTHY
            save(cfg)
        elif rest:
            print(f"narrate wants on or off, not {rest[0]!r}", file=sys.stderr)
            return 2
        else:
            cfg["narrate"] = not cfg.get("narrate")
            save(cfg)
        print("narration " + ("on: mid-turn preambles will be spoken too"
                              if cfg["narrate"] else "off: only the final answer"))
        return 0

    if cmd in ("full", "brief", "summary"):
        cfg["long"] = {"full": "full", "brief": "trim", "summary": "summary"}[cmd]
        cfg["truncate"] = cfg["long"] != "full"  # keep the legacy key honest
        save(cfg)
        print({
            "trim": f"BRIEF: long answers cut at {cfg.get('max_chars')} chars",
            "full": "FULL: long answers spoken in full",
            "summary": f"SUMMARY: long answers reduced to under {cfg.get('max_chars')} chars",
        }[cfg["long"]])
        return 0

    if cmd == "status":
        show(cfg)
        return 0

    if cmd in ("again", "replay"):
        full = ""
        try:
            full = LASTANSWER.read_text().strip()
        except Exception:
            pass
        if not full:
            print("nothing to replay yet", file=sys.stderr)
            return 2
        hush()
        speak(full, cfg)
        print(f"replaying {len(full)} chars in full")
        return 0

    if cmd == "hush":
        print("stopped" if hush() else "nothing was speaking")
        return 0

    if cmd == "install-kokoro":
        return install_kokoro()

    if cmd == "kokoro-voices":
        names = kokoro_voices()
        if not names:
            print("kokoro is not installed; run: earshot install-kokoro",
                  file=sys.stderr)
            return 2
        for name in names:
            print(("*" if name == cfg.get("kokoro_voice") else " ") + " " + name)
        return 0

    if cmd == "voices":
        want = (rest[0] if rest else "en").lower()
        rows = [(n, loc) for n, loc in installed_voices() if want in loc.lower()]
        if not rows:
            rows = [(n, loc) for n, loc in installed_voices() if want in n.lower()]
        width = max((len(n) for n, _ in rows), default=0)
        for name, loc in rows:
            star = " *" if name == cfg.get("voice") else "  "
            print(f"{star}{name.ljust(width)}  {loc}")
        if rows:
            print('\n  earshot set voice "<name>"   (the name only; the locale is ignored)')
        return 0

    if cmd == "set":
        if len(rest) != 2:
            print("usage: earshot set <key> <value>", file=sys.stderr)
            return 2
        key, value = rest
        if key not in DEFAULTS:
            print(f"unknown key {key!r}; try: {', '.join(sorted(DEFAULTS))}", file=sys.stderr)
            return 2
        if key in BOOLS:
            # Anything unrecognised used to read as False, so a typo quietly
            # turned a setting off and said it had worked.
            if value.lower() not in TRUTHY + FALSEY:
                print(f"{key} wants on or off, not {value!r}", file=sys.stderr)
                return 2
            cfg[key] = value.lower() in TRUTHY
        elif key in INTS or key in FLOATS:
            try:
                cfg[key] = int(value) if key in INTS else float(value)
            except ValueError:
                print(f"{key} wants a number", file=sys.stderr)
                return 2
        elif key == "long":
            if value.lower() not in LONG_MODES:
                print(f"long must be one of: {', '.join(LONG_MODES)}", file=sys.stderr)
                return 2
            cfg[key] = value.lower()
            cfg["truncate"] = cfg[key] != "full"
        elif key == "engine":
            value = value.lower()
            if value not in ENGINES:
                print(f"engine must be one of: {', '.join(ENGINES)}", file=sys.stderr)
                return 2
            if value == "kokoro":
                missing = kokoro_paths()[2]
                if missing:
                    print("kokoro is not installed; run: earshot install-kokoro",
                          file=sys.stderr)
                    return 2
            cfg[key] = value
        elif key == "kokoro_voice":
            names = kokoro_voices()
            if names and value not in names:
                print(f"no kokoro voice called {value!r}", file=sys.stderr)
                close = difflib.get_close_matches(value, names, n=5, cutoff=0.5)
                print("try: " + ", ".join(close or names[:8]), file=sys.stderr)
                return 2
            cfg[key] = value
        elif key == "voice":
            if value.lower() in ("", "none", "default", "system"):
                cfg[key] = None
            else:
                name, close = resolve_voice(value)
                if name is None:
                    print(f"no installed voice called {value!r}", file=sys.stderr)
                    if close:
                        print("did you mean: " + ", ".join(repr(c) for c in close[:5]),
                              file=sys.stderr)
                    else:
                        print("`earshot voices` lists what you have", file=sys.stderr)
                    return 2
                cfg[key] = name
        else:
            cfg[key] = value
        save(cfg)
        print(f"{key} = {cfg[key]}")
        return 0

    if cmd == "test":
        text = " ".join(rest) or "earshot is working. This is how Claude will sound."
        speak(for_speech(clean(text, cfg), cfg), cfg)
        print("speaking...")
        return 0

    print(__doc__.strip())
    return 0 if cmd in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as exc:  # a hook must never break the session
        log(f"crash: {exc!r}")
        sys.exit(0)
