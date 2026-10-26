#!/usr/bin/env python3
"""Jynx desktop app: chat with Jynx by text or voice.

No arguments opens the window; `jynx "message"` asks from the terminal and prints the reply.
The brain is Claude Code (`claude -p`) running in the project folder, so CLAUDE.md and
.claude/settings.json apply exactly like the terminal Jynx.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
VOICE_MODEL = MODELS / "en_US-ryan-medium.onnx"
SESSION_FILE = Path.home() / ".cache/jynx/session"
# Hyprland's exec env doesn't load ~/.bashrc, so fnm's claude may not be on PATH
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/share/fnm/aliases/default/bin/claude")


def ask(text, session_id=None):
    """Send one message to Jynx. Returns (reply, session_id)."""
    cmd = [CLAUDE, "-p", text, "--output-format", "json"]
    if session_id:
        cmd += ["--resume", session_id]
    try:
        out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
        data = json.loads(out.stdout)
    except subprocess.TimeoutExpired:
        return "That took too long (10 min), so I stopped it.", session_id
    except json.JSONDecodeError:
        if session_id:  # saved session may be gone; start a fresh one
            return ask(text)
        return f"Error: {(out.stderr or out.stdout).strip()[:300]}", None
    reply = data.get("result") or "(no reply)"
    if data.get("permission_denials"):
        reply += "\n\n(Some of that needs your approval. Ask me in the terminal Jynx: SUPER+CTRL+A.)"
    return reply, data.get("session_id", session_id)


def load_session():
    try:
        return SESSION_FILE.read_text().strip() or None
    except OSError:
        return None


def save_session(session_id):
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(session_id or "")


def clean_for_speech(text):
    """Strip what sounds bad read aloud: code blocks, links, markdown symbols."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


class Voice:
    """Mic → text with faster-whisper, text → speech with piper. Models load on first use."""

    def __init__(self):
        self._stt = self._tts = self._rec = self._player = None
        self._wav = None

    def start_recording(self):
        self.stop_speaking()
        fd, self._wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        self._rec = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", self._wav])

    def stop_and_transcribe(self):
        import numpy as np

        self._rec.send_signal(signal.SIGINT)  # SIGINT lets pw-record finish the WAV header
        self._rec.wait(5)
        try:
            with wave.open(self._wav) as w:
                audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        except (wave.Error, EOFError):
            return ""
        finally:
            os.unlink(self._wav)
        if self._stt is None:
            from faster_whisper import WhisperModel

            self._stt = WhisperModel("base", device="cpu", compute_type="int8", download_root=str(MODELS))
        # numpy input: faster-whisper's own file decoder breaks with PyAV 19
        segments, _ = self._stt.transcribe(audio, vad_filter=True)
        return "".join(s.text for s in segments).strip()

    def speak(self, text):
        text = clean_for_speech(text)
        if not text:
            return
        if self._tts is None:
            from piper import PiperVoice

            self._tts = PiperVoice.load(str(VOICE_MODEL))
        with tempfile.NamedTemporaryFile(suffix=".wav") as f:
            with wave.open(f.name, "wb") as w:
                self._tts.synthesize_wav(text, w)
            self._player = subprocess.Popen(["pw-play", f.name])
            self._player.wait()

    def stop_speaking(self):
        if self._player and self._player.poll() is None:
            self._player.terminate()


CSS = """
window, .chat { background: #0f0a0a; }
headerbar { background: #1a1110; color: #f1dfdc; }
.bubble { padding: 8px 12px; border-radius: 14px; color: #f1dfdc; }
.me { background: #8b1a1a; }
.jynx { background: #1a1110; border: 1px solid #423735; }
.status { color: #a89a97; font-size: small; }
.inputbar { padding: 10px; background: #1a1110; }
entry { background: #0f0a0a; color: #f1dfdc; }
button.recording, button.suggested-action { background: #e0262b; color: #0f0a0a; }
"""


def run_gui():
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, GLib, Gtk

    voice = Voice()
    state = {"session": load_session(), "recording": False, "speak": True}

    def build(app):
        if app.get_windows():  # already open: SUPER+A just brings it forward
            app.get_windows()[0].present()
            return
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        win = Adw.ApplicationWindow(application=app, title="Jynx", default_width=460, default_height=640)
        header = Adw.HeaderBar()
        new_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New chat")
        speak_btn = Gtk.ToggleButton(icon_name="audio-volume-high-symbolic", active=True, tooltip_text="Speak replies")
        header.pack_start(new_btn)
        header.pack_end(speak_btn)

        msgs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        msgs.add_css_class("chat")
        scroller = Gtk.ScrolledWindow(child=msgs, vexpand=True)
        scroller.add_css_class("chat")
        status = Gtk.Label(xalign=0, margin_start=14)
        status.add_css_class("status")

        mic = Gtk.Button(icon_name="audio-input-microphone-symbolic", tooltip_text="Talk (click again to send)")
        entry = Gtk.Entry(hexpand=True, placeholder_text="Message Jynx…")
        send_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Send")
        send_btn.add_css_class("suggested-action")
        bar = Gtk.Box(spacing=8)
        bar.add_css_class("inputbar")
        for w in (mic, entry, send_btn):
            bar.append(w)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for w in (scroller, status, bar):
            body.append(w)
        view = Adw.ToolbarView(content=body)
        view.add_top_bar(header)
        win.set_content(view)

        def add(text, who):
            lbl = Gtk.Label(label=text, wrap=True, xalign=0, selectable=True, max_width_chars=48)
            lbl.add_css_class("bubble")
            lbl.add_css_class(who)
            lbl.set_halign(Gtk.Align.END if who == "me" else Gtk.Align.START)
            msgs.append(lbl)
            adj = scroller.get_vadjustment()
            GLib.timeout_add(50, lambda: adj.set_value(adj.get_upper()) or False)

        def busy(text):
            status.set_text(text)
            for w in (entry, send_btn, mic):
                w.set_sensitive(not text or state["recording"] and w is mic)

        def send(text):
            text = text.strip()
            if not text:
                return
            entry.set_text("")
            add(text, "me")
            busy("Jynx is thinking…")

            def work():
                reply, sid = ask(text, state["session"])
                state["session"] = sid
                save_session(sid)
                GLib.idle_add(done, reply)

            threading.Thread(target=work, daemon=True).start()

        def done(reply):
            add(reply, "jynx")
            busy("")
            if speak_btn.get_active():
                threading.Thread(target=voice.speak, args=(reply,), daemon=True).start()

        def on_mic(_):
            if not state["recording"]:
                try:
                    voice.start_recording()
                except OSError as e:
                    status.set_text(f"Mic error: {e}")
                    return
                state["recording"] = True
                mic.add_css_class("recording")
                busy("Listening… click the mic again to send")
                return
            state["recording"] = False
            mic.remove_css_class("recording")
            busy("Catching what you said…")

            def work():
                text = voice.stop_and_transcribe()
                GLib.idle_add(lambda: send(text) if text else (busy(""), status.set_text("Didn't catch that, try again")))

            threading.Thread(target=work, daemon=True).start()

        def on_new(_):
            state["session"] = None
            save_session(None)
            for child in list(msgs):
                msgs.remove(child)
            add("New chat. What's up?", "jynx")

        entry.connect("activate", lambda e: send(e.get_text()))
        send_btn.connect("clicked", lambda _: send(entry.get_text()))
        mic.connect("clicked", on_mic)
        new_btn.connect("clicked", on_new)
        speak_btn.connect("toggled", lambda b: b.get_active() or voice.stop_speaking())

        add("Hey! Type to me or hit the mic and talk.", "jynx")
        win.present()
        entry.grab_focus()

    app = Adw.Application(application_id="io.github.sahan8.Jynx")
    app.connect("activate", build)
    app.run([])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        reply, sid = ask(" ".join(sys.argv[1:]), load_session())
        save_session(sid)
        print(reply)
    else:
        run_gui()
