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
print("ok")
