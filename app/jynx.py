#!/usr/bin/env python3
"""Jynx desktop app: chat with Jynx by text or voice.

No arguments opens the window; `jynx "message"` asks from the terminal and prints the reply.
The brain is Claude Code (`claude -p`) running in the project folder, so CLAUDE.md and
.claude/settings.json apply exactly like the terminal Jynx.
"""
import json
import math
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


MUTE_FILE = Path.home() / ".cache/jynx/muted"


def is_muted():
    return MUTE_FILE.exists()


def set_muted(muted):
    MUTE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if muted:
        MUTE_FILE.touch()
    else:
        MUTE_FILE.unlink(missing_ok=True)


def read_cpu():
    """(idle, total) jiffies from /proc/stat."""
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:]]
    return v[3] + v[4], sum(v)


def cpu_percent(prev, cur):
    idle, total = cur[0] - prev[0], cur[1] - prev[1]
    return 0 if total <= 0 else round(100 * (1 - idle / total))


def ram_gb():
    """(used, total) in GB from /proc/meminfo."""
    with open("/proc/meminfo") as f:
        m = {line.split(":")[0]: int(line.split()[1]) for line in f}
    return (m["MemTotal"] - m["MemAvailable"]) / 2**20, m["MemTotal"] / 2**20


RED = (0.88, 0.15, 0.17)
MODES = {  # mode: (status text, ring speed, pulse speed)
    "idle": ("ONLINE", 0.4, 2),
    "listening": ("LISTENING", 1.6, 6),
    "thinking": ("PROCESSING", 3.0, 3),
    "speaking": ("SPEAKING", 0.9, 9),
}


def draw_orb(cr, w, h, t, mode):
    """Arc-reactor style orb: rotating rings and a pulsing core; speed shows what Jynx is doing."""
    import cairo

    _, speed, beat = MODES[mode]
    cx, cy, r = w / 2, h / 2, min(w, h) / 2 - 8
    a = t * speed
    pulse = 0.5 + 0.5 * math.sin(t * beat)
    full = 2 * math.pi

    glow = cairo.RadialGradient(cx, cy, 0, cx, cy, r)
    glow.add_color_stop_rgba(0, *RED, 0.35 + 0.25 * pulse)
    glow.add_color_stop_rgba(0.45, *RED, 0.08)
    glow.add_color_stop_rgba(1, *RED, 0)
    cr.set_source(glow)
    cr.arc(cx, cy, r, 0, full)
    cr.fill()

    cr.set_line_width(3)
    for i in range(12):
        s = a + i * math.pi / 6
        cr.set_source_rgba(*RED, 0.9 if i % 3 == 0 else 0.4)
        cr.arc(cx, cy, r * 0.92, s, s + 0.32)
        cr.stroke()

    cr.set_line_width(1.5)
    cr.set_source_rgba(0.95, 0.87, 0.86, 0.5)
    for i in range(36):
        s = -a * 1.5 + i * math.pi / 18
        cr.arc(cx, cy, r * 0.74, s, s + 0.06)
        cr.stroke()

    cr.set_line_width(6)
    cr.set_source_rgba(*RED, 0.9)
    cr.arc(cx, cy, r * 0.55, a * 2, a * 2 + 4.5)
    cr.stroke()

    core_r = r * (0.28 + 0.06 * pulse)
    core = cairo.RadialGradient(cx, cy, 0, cx, cy, core_r)
    core.add_color_stop_rgba(0, 1, 0.95, 0.93, 1)
    core.add_color_stop_rgba(0.4, 1, 0.35, 0.35, 0.95)
    core.add_color_stop_rgba(1, *RED, 0)
    cr.set_source(core)
    cr.arc(cx, cy, core_r, 0, full)
    cr.fill()


CSS = """
window, .chat { background: #0a0606; }
* { font-family: "JetBrainsMono Nerd Font", monospace; }
headerbar { background: #0a0606; color: #f1dfdc; box-shadow: none; }
.stats { color: #a89a97; font-size: small; letter-spacing: 1px; }
.mode { color: #e0262b; font-weight: bold; letter-spacing: 4px; font-size: small; }
.who { font-size: x-small; letter-spacing: 2px; color: #a89a97; }
.msg { color: #f1dfdc; }
.jynx { border-left: 2px solid #e0262b; padding-left: 10px; }
.me { border-right: 2px solid #423735; padding-right: 10px; }
.me .msg { color: #d9c8c4; }
.inputbar { padding: 10px; background: #120b0b; border-top: 1px solid #2a1c1b; }
entry { background: #0a0606; color: #f1dfdc; border: 1px solid #423735; }
button.recording, button.suggested-action { background: #e0262b; color: #0a0606; }
button.muted { color: #e0262b; }
"""


def run_gui():
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, GLib, Gtk

    voice = Voice()
    state = {"session": load_session(), "recording": False, "mode": "idle", "t": 0.0, "cpu": read_cpu()}

    def build(app):
        if app.get_windows():  # already open: SUPER+A just brings it forward
            app.get_windows()[0].present()
            return
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        win = Adw.ApplicationWindow(application=app, title="Jynx", default_width=480, default_height=680)
        stats = Gtk.Label()
        stats.add_css_class("stats")
        header = Adw.HeaderBar(title_widget=stats)
        new_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New chat")
        mute_btn = Gtk.ToggleButton(tooltip_text="Mute Jynx's voice (Ctrl+M)")
        header.pack_start(new_btn)
        header.pack_end(mute_btn)

        orb = Gtk.DrawingArea(content_height=190, hexpand=True, margin_top=4, tooltip_text="Click and talk")
        orb.set_draw_func(lambda _a, cr, w, h: draw_orb(cr, w, h, state["t"], state["mode"]))
        mode_lbl = Gtk.Label(margin_bottom=6)
        mode_lbl.add_css_class("mode")

        msgs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=8, margin_bottom=12, margin_start=16, margin_end=16)
        msgs.add_css_class("chat")
        scroller = Gtk.ScrolledWindow(child=msgs, vexpand=True)
        scroller.add_css_class("chat")

        mic = Gtk.Button(icon_name="audio-input-microphone-symbolic", tooltip_text="Talk (click again to send)")
        entry = Gtk.Entry(hexpand=True, placeholder_text="Talk to Jynx…")
        send_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Send")
        send_btn.add_css_class("suggested-action")
        bar = Gtk.Box(spacing=8)
        bar.add_css_class("inputbar")
        for w in (mic, entry, send_btn):
            bar.append(w)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for w in (orb, mode_lbl, scroller, bar):
            body.append(w)
        view = Adw.ToolbarView(content=body)
        view.add_top_bar(header)
        win.set_content(view)

        def tick(_w, clock):
            state["t"] = clock.get_frame_time() / 1e6
            orb.queue_draw()
            return True

        def update_stats():
            cur = read_cpu()
            used, total = ram_gb()
            stats.set_text(f"{GLib.DateTime.new_now_local().format('%H:%M')}  ·  CPU {cpu_percent(state['cpu'], cur)}%  ·  RAM {used:.1f}/{total:.1f}G")
            state["cpu"] = cur
            return True

        def set_mode(mode, text=None):
            state["mode"] = mode
            mode_lbl.set_text(f"● {text or MODES[mode][0]}")
            busy = mode == "thinking"
            for w in (entry, send_btn):
                w.set_sensitive(not busy and not state["recording"])
            mic.set_sensitive(not busy)

        def set_mute(muted):
            set_muted(muted)
            mute_btn.set_icon_name("audio-volume-muted-symbolic" if muted else "audio-volume-high-symbolic")
            (mute_btn.add_css_class if muted else mute_btn.remove_css_class)("muted")
            if muted:
                voice.stop_speaking()

        def add(text, who):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.add_css_class(who)
            align = Gtk.Align.END if who == "me" else Gtk.Align.START
            box.set_halign(align)
            name = Gtk.Label(label="YOU" if who == "me" else "JYNX", halign=align)
            name.add_css_class("who")
            msg = Gtk.Label(label=text, wrap=True, xalign=1 if who == "me" else 0, selectable=True, max_width_chars=44)
            msg.add_css_class("msg")
            box.append(name)
            box.append(msg)
            msgs.append(box)
            adj = scroller.get_vadjustment()
            GLib.timeout_add(50, lambda: adj.set_value(adj.get_upper()) or False)

        def send(text):
            text = text.strip()
            if not text:
                return
            entry.set_text("")
            add(text, "me")
            set_mode("thinking")

            def work():
                reply, sid = ask(text, state["session"])
                state["session"] = sid
                save_session(sid)
                GLib.idle_add(done, reply)

            threading.Thread(target=work, daemon=True).start()

        def done(reply):
            add(reply, "jynx")
            if mute_btn.get_active():
                set_mode("idle")
                return
            set_mode("speaking")

            def work():
                voice.speak(reply)
                GLib.idle_add(lambda: state["mode"] == "speaking" and set_mode("idle"))

            threading.Thread(target=work, daemon=True).start()

        def on_mic(*_):
            if state["mode"] == "thinking":
                return
            if not state["recording"]:
                try:
                    voice.start_recording()
                except OSError as e:
                    set_mode("idle", f"MIC ERROR: {e}")
                    return
                state["recording"] = True
                mic.add_css_class("recording")
                set_mode("listening", "LISTENING · CLICK AGAIN TO SEND")
                return
            state["recording"] = False
            mic.remove_css_class("recording")
            set_mode("thinking")

            def work():
                text = voice.stop_and_transcribe()
                GLib.idle_add(lambda: send(text) if text else set_mode("idle", "DIDN'T CATCH THAT"))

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
        click = Gtk.GestureClick()
        click.connect("released", on_mic)
        orb.add_controller(click)
        new_btn.connect("clicked", on_new)
        mute_btn.connect("toggled", lambda b: set_mute(b.get_active()))
        keys = Gtk.ShortcutController()
        keys.add_shortcut(Gtk.Shortcut(
            trigger=Gtk.ShortcutTrigger.parse_string("<Control>m"),
            action=Gtk.CallbackAction.new(lambda *_: mute_btn.set_active(not mute_btn.get_active()) or True),
        ))
        win.add_controller(keys)

        mute_btn.set_active(is_muted())
        set_mute(is_muted())
        orb.add_tick_callback(tick)
        update_stats()
        GLib.timeout_add_seconds(2, update_stats)
        set_mode("idle")
        add("Hey! Type to me, or click the orb and talk.", "jynx")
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
