"""Run: .venv/bin/python tests/test_jynx.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import jynx

assert jynx.clean_for_speech("Done! Run `ls`:\n```bash\nls -la\n```\nSee https://x.io/a") == "Done! Run ls: See a link"
assert jynx.clean_for_speech("**Volume** set to _30%_") == "Volume set to 30%"
assert jynx.clean_for_speech("```only code```") == ""

jynx.SESSION_FILE = Path(tempfile.mkdtemp()) / "sub" / "session"
assert jynx.load_session() is None
jynx.save_session("abc")
assert jynx.load_session() == "abc"
jynx.save_session(None)
assert jynx.load_session() is None
jynx.MUTE_FILE = jynx.SESSION_FILE.parent / "muted"
assert not jynx.is_muted()
jynx.set_muted(True)
assert jynx.is_muted()
jynx.set_muted(False)
jynx.set_muted(False)  # unmuting twice must not crash
assert not jynx.is_muted()

assert jynx.cpu_percent((100, 1000), (150, 1100)) == 50
assert jynx.cpu_percent((100, 1000), (100, 1000)) == 0
used, total = jynx.ram_gb()
assert 0 < used < total

import cairo

surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 200)
for mode in jynx.MODES:
    jynx.draw_orb(cairo.Context(surface), 300, 200, 1.5, mode)
print("ok")
