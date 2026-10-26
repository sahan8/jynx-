"""Run: .venv/bin/python tests/test_jynx.py"""
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import numpy as np

import jynx

assert jynx.clean_for_speech("Done! Run `ls`:\n```bash\nls -la\n```\nSee https://x.io/a") == "Done! Run ls: See a link"
assert jynx.clean_for_speech("**Volume** set to _30%_") == "Volume set to 30%"
assert jynx.clean_for_speech("```only code```") == ""

jynx.STATE_DIR = Path(tempfile.mkdtemp()) / "sub"
jynx.SESSION_FILE = jynx.STATE_DIR / "session"
assert jynx.load_session() is None
jynx.save_session("abc")
assert jynx.load_session() == "abc"
jynx.save_session(None)
assert jynx.load_session() is None

jynx.PASSWORD_FILE = jynx.STATE_DIR / "password"
assert not jynx.has_password() and not jynx.check_password("anything")
jynx.set_password("hunter22")
assert jynx.check_password("hunter22") and not jynx.check_password("hunter2")
assert "hunter22" not in jynx.PASSWORD_FILE.read_text()
assert jynx.PASSWORD_FILE.stat().st_mode & 0o077 == 0

assert not jynx.flag("muted")
jynx.set_flag("muted", True)
assert jynx.flag("muted")
jynx.set_flag("muted", False)
jynx.set_flag("muted", False)  # turning off twice must not crash
assert not jynx.flag("muted")

# wake word
assert jynx.split_wake("Jinx, turn the volume down.") == "turn the volume down"
assert jynx.split_wake("Hey Jynx open Firefox") == "open Firefox"
assert jynx.split_wake("Jinx.") == ""
assert jynx.split_wake("I bought new jeans") is None
assert jynx.split_wake("Thank you.") is None

# approvals allow only the exact commands that were asked
bash = {"tool_name": "Bash", "tool_input": {"command": "ls ~/Projects | head -3"}}
assert jynx.approval_rules([bash]) == ["Bash(ls ~/Projects | head -3)", "Bash(ls ~/Projects)", "Bash(head -3)"]
assert jynx.approval_rules([{"tool_name": "Write", "tool_input": {"file_path": "/home/u/a.txt"}}]) == ["Write(//home/u/a.txt)"]
assert jynx.approval_rules([bash, bash]) == jynx.approval_rules([bash])
assert jynx.describe(bash) == "ls ~/Projects | head -3"


# WakeListener: quiet, a 1 s loud phrase, quiet -> whisper is asked once, the command comes out
class FakeVoice:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def transcribe(self, audio, hotwords=None, vad=True):
        self.calls += 1
        return self.text


def run_listener(text, paused=False):
    rng = np.random.default_rng(0)
    quiet = rng.normal(0, 70, 16000).astype(np.int16)
    loud = rng.normal(0, 3000, 16000).astype(np.int16)
    proc = type("P", (), {"stdout": io.BytesIO(np.concatenate([quiet, loud, quiet]).tobytes())})()
    events, voice = [], FakeVoice(text)
    jynx.WakeListener(voice, lambda k, t: events.append((k, t)), lambda: paused)._run(proc)
    return events, voice.calls


assert run_listener("Jinx, open Firefox.") == ([("command", "open Firefox")], 1)
assert run_listener("Jinx.") == ([("wake", "")], 1)
assert run_listener("some other talk") == ([], 2)  # short phrase without "Jynx": checked again with the hint
assert run_listener("Jinx, open Firefox.", paused=True) == ([], 0)

used, total = jynx.ram_gb()
assert 0 < used < total
assert jynx.cpu_percent((100, 1000), (150, 1100)) == 50
assert jynx.cpu_percent((100, 1000), (100, 1000)) == 0

import cairo

surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 200)
for mode in jynx.MODES:
    jynx.draw_orb(cairo.Context(surface), 300, 200, 1.5, mode)
print("ok")
