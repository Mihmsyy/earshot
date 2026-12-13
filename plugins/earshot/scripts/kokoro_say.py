#!/usr/bin/env python3
"""Synthesise stdin with Kokoro and play it. Run by earshot, not by hand.

Kept out of earshot.py because it needs its own interpreter: onnxruntime has
no wheel for every Python, so this runs inside ~/.earshot/kokoro-venv while
earshot itself runs on whatever python3 the hook found.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile


def main() -> int:
    text = sys.stdin.read().strip()
    if not text:
        return 0

    home = os.environ.get("EARSHOT_HOME") or os.path.expanduser("~/.earshot")
    model = os.path.join(home, "kokoro-v1.0.onnx")
    voices = os.path.join(home, "voices-v1.0.bin")
    voice = os.environ.get("EARSHOT_KOKORO_VOICE", "af_heart")
    try:
        speed = float(os.environ.get("EARSHOT_KOKORO_SPEED", "1.0"))
    except ValueError:
        speed = 1.0

    import soundfile
    from kokoro_onnx import Kokoro

    samples, rate = Kokoro(model, voices).create(
        text, voice=voice, speed=speed, lang="en-us"
    )

    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
            path = fh.name
        soundfile.write(path, samples, rate)
        subprocess.run(["afplay", path], check=False)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
