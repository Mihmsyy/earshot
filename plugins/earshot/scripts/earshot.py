#!/usr/bin/env python3
"""earshot - speak Claude Code's answers out loud.

One file, two jobs:

  hooks   speak-hook / hush-hook  are wired to Stop and UserPromptSubmit.
  cli     on / off / toggle / status / voices / set / test  are for humans.

State lives in ~/.earshot (override with EARSHOT_HOME).
"""

import difflib
import json
import os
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
LOGFILE = HOME / "earshot.log"

DEFAULTS = {
    "enabled": False,
    "voice": None,          # None = system voice; see `earshot voices`
    "rate": 190,            # words per minute
    "max_chars": 700,       # stop speaking past this, at a sentence boundary
    "shorten_paths": True,  # /Users/me/src/thing.py -> "thing.py"
    "skip_code": True,      # drop fenced blocks instead of reading them
    "wait_secs": 4.0,       # how long to wait for the final message to land
    "debug": False,         # log the raw hook payload
}

BOOLS = {"enabled", "shorten_paths", "skip_code", "debug"}
INTS = {"rate", "max_chars"}
FLOATS = {"wait_secs"}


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
    start = 0
    for i, rec in enumerate(rows):
        if rec.get("type") == "user":
            start = i + 1

    for rec in reversed(rows[start:]):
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

def speak(text: str, cfg: dict) -> None:
    cmd = ["say"]
    if cfg.get("voice"):
        cmd += ["-v", str(cfg["voice"])]
    if cfg.get("rate"):
        cmd += ["-r", str(cfg["rate"])]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # outlive this hook process
        )
    except FileNotFoundError:
        log("`say` not found - earshot needs macOS")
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
    """Stop our own `say`, and only ours."""
    try:
        pid = int(PIDFILE.read_text().strip())
    except Exception:
        return False
    try:
        comm = subprocess.run(
            ["ps", "-p", str(pid), "-o", "comm="],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except Exception:
        comm = ""
    if comm.rsplit("/", 1)[-1] != "say":
        PIDFILE.unlink(missing_ok=True)
        return False
    try:
        os.kill(pid, signal.SIGTERM)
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

    try:
        spoken = LASTFILE.read_text().strip()
    except Exception:
        spoken = ""

    found = final_answer(path, float(cfg.get("wait_secs") or 0), spoken)
    if not found:
        return 0
    uuid, raw = found

    text = trim(clean(raw, cfg), int(cfg.get("max_chars") or 0))
    if not text:
        return 0

    hush()  # never stack two voices
    speak(text, cfg)
    if uuid:
        HOME.mkdir(parents=True, exist_ok=True)
        LASTFILE.write_text(uuid)
    log(f"spoke {len(text)} chars")
    return 0


def hush_hook() -> int:
    if load().get("enabled"):
        hush()
    return 0


# -------------------------------------------------------------------- cli

def show(cfg: dict) -> None:
    state = "on" if cfg.get("enabled") else "off"
    print(f"earshot is {state}")
    print(f"  voice        {cfg.get('voice') or '(system default)'}")
    print(f"  rate         {cfg.get('rate')} wpm")
    print(f"  max_chars    {cfg.get('max_chars')}")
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

    cfg = load()

    if cmd in ("on", "off", "toggle"):
        cfg["enabled"] = (cmd == "on") if cmd != "toggle" else not cfg.get("enabled")
        save(cfg)
        print(f"earshot is {'on' if cfg['enabled'] else 'off'}")
        if not cfg["enabled"]:
            hush()
        return 0

    if cmd == "status":
        show(cfg)
        return 0

    if cmd == "hush":
        print("stopped" if hush() else "nothing was speaking")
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
            cfg[key] = value.lower() in ("1", "true", "yes", "on")
        elif key in INTS or key in FLOATS:
            try:
                cfg[key] = int(value) if key in INTS else float(value)
            except ValueError:
                print(f"{key} wants a number", file=sys.stderr)
                return 2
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
        speak(trim(clean(text, cfg), int(cfg.get("max_chars") or 0)), cfg)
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
