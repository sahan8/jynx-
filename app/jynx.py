#!/usr/bin/env python3
"""Jynx desktop app: chat with Jynx by text or voice.

No arguments opens the window; `--background` starts hidden (wake word only);
`jynx "message"` asks from the terminal and prints the reply.
The brain is Claude Code (`claude -p`) running in the project folder, so CLAUDE.md and
.claude/settings.json apply exactly like the terminal Jynx.
"""
import collections
import getpass
import hashlib
import hmac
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
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
VOICE_MODEL = MODELS / "en_US-lessac-high.onnx"
STATE_DIR = Path.home() / ".cache/jynx"
SESSION_FILE = STATE_DIR / "session"
PASSWORD_FILE = Path.home() / ".config/jynx/password"
# Hyprland's exec env doesn't load ~/.bashrc, so fnm's claude may not be on PATH
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/share/fnm/aliases/default/bin/claude")


def ask(text, session_id=None, allow=()):
    """Send one message to Jynx. `allow` = extra permission rules for this run only.
    Returns (reply, session_id, denials); denials = tool calls that need my approval."""
    cmd = [CLAUDE, "-p", text, "--output-format", "json"]
    if session_id:
        cmd += ["--resume", session_id]
    if allow:
        # --settings JSON keeps each rule whole; home access because approved commands often touch ~/...
        cmd += ["--settings", json.dumps({"permissions": {"allow": list(allow)}}), "--add-dir", str(Path.home())]
    try:
        out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
        data = json.loads(out.stdout)
    except subprocess.TimeoutExpired:
        return "That took too long (10 min), so I stopped it.", session_id, []
    except json.JSONDecodeError:
        if session_id:  # saved session may be gone; start a fresh one
            return ask(text, allow=allow)
        return f"Error: {(out.stderr or out.stdout).strip()[:300]}", None, []
    return data.get("result") or "(no reply)", data.get("session_id", session_id), data.get("permission_denials") or []


def describe(denial):
    """What Jynx wants to do, in one line for the approval card."""
    inp = denial.get("tool_input", {})
    if denial["tool_name"] == "Bash":
        return inp.get("command", "")
    if "file_path" in inp:
        return f"{denial['tool_name']} {inp['file_path']}"
    return f"{denial['tool_name']} {json.dumps(inp)[:120]}"


def approval_rules(denials):
    """Exact-match permission rules, so one approval allows only what was asked."""
    rules = []
    for d in denials:
        tool, inp = d["tool_name"], d.get("tool_input", {})
        if tool == "Bash":
            command = inp.get("command", "").strip()
            # Claude Code checks each part of a pipeline/chain on its own, so allow each exact part too
            parts = [p.strip() for p in re.split(r"\|\||&&|[|;]", command)]
            rules += [f"Bash({c})" for c in [command, *parts] if c]
        elif "file_path" in inp:
            path = inp["file_path"]
            rules.append(f"{tool}(/{path})" if path.startswith("/") else f"{tool}({path})")  # "//" = absolute path
        else:
            rules.append(tool)
    return list(dict.fromkeys(rules))


def load_session():
    try:
        return SESSION_FILE.read_text().strip() or None
    except OSError:
        return None


def save_session(session_id):
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(session_id or "")


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def has_password():
    return PASSWORD_FILE.exists()


def set_password(password):
    """Store a salted scrypt hash (never the password), readable only by me."""
    salt = os.urandom(16)
    PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
    PASSWORD_FILE.touch(mode=0o600)
    PASSWORD_FILE.write_text(f"{salt.hex()}:{_hash(password, salt).hex()}")


def check_password(password):
    try:
        salt, digest = PASSWORD_FILE.read_text().strip().split(":")
    except (OSError, ValueError):
        return False
    return hmac.compare_digest(_hash(password, bytes.fromhex(salt)), bytes.fromhex(digest))


def flag(name):
    """On/off settings that survive restarts, stored as files in ~/.cache/jynx."""
    return (STATE_DIR / name).exists()


def set_flag(name, on):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if on:
        (STATE_DIR / name).touch()
    else:
        (STATE_DIR / name).unlink(missing_ok=True)


def clean_for_speech(text):
    """Strip what sounds bad read aloud: code blocks, links, markdown symbols."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


# whisper writes the made-up name "Jynx" in many ways
WAKE = re.compile(r"\b(jynx|jinx|jinks|jenks|jings|jinxs)\b[\s,.!?]*", re.I)


def split_wake(text):
    """'Jinx, volume down' -> 'volume down'; 'Jinx.' -> ''; no wake word -> None."""
    m = WAKE.search(text)
    return None if m is None else text[m.end():].strip(" ,.!?")


class Voice:
    """Mic → text with faster-whisper, text → speech with piper. Models load on first use."""

    def __init__(self):
        self._stt = self._tts = self._rec = self._player = None
        self._wav = None
        self._stt_lock = threading.Lock()  # wake listener and mic button share one model

    def transcribe(self, audio, hotwords=None, vad=True):
        """audio: float32 numpy, 16 kHz mono. vad=False when the caller already cut out the speech."""
        with self._stt_lock:
            if self._stt is None:
                from faster_whisper import WhisperModel

                self._stt = WhisperModel("base", device="cpu", compute_type="int8", download_root=str(MODELS))
            # numpy input: faster-whisper's own file decoder breaks with PyAV 19.
            # English only: auto-detect turns Singlish/room chatter into Sinhala or Urdu script
            segments, _ = self._stt.transcribe(audio, language="en", vad_filter=vad, hotwords=hotwords)
            return "".join(s.text for s in segments).strip()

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
        return self.transcribe(audio)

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


class WakeListener:
    """Always-on mic: cuts speech into phrases by loudness, and whisper checks each phrase for "Jynx".
    on_event(kind, text): "wake" (said only "Jynx"), "command" (what to do), "timeout" (nothing said after "Jynx")."""

    FRAME = 480  # 30 ms at 16 kHz
    QUIET_END = 27  # 0.8 s of quiet ends a phrase
    MAX_FRAMES = 333  # 10 s
    MIN_FRAMES = 12  # shorter blips (clicks, coughs) are ignored
    ARMED_SECONDS = 8  # after a bare "Jynx", the next phrase is the command

    def __init__(self, voice, on_event, paused):
        self.voice, self.on_event, self.paused = voice, on_event, paused
        self._proc = None
        self._armed_until = 0.0

    def start(self):
        if self._proc is None:
            self._proc = subprocess.Popen(
                ["pw-record", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            threading.Thread(target=self._run, args=(self._proc,), daemon=True).start()

    def stop(self):
        if self._proc:
            self._proc.terminate()
            self._proc = None

    def _run(self, proc):
        import numpy as np

        floor, phrase, quiet = 100.0, [], 0
        pre = collections.deque(maxlen=10)  # keep 0.3 s before speech starts
        while True:
            buf = proc.stdout.read(self.FRAME * 2)
            if len(buf) < self.FRAME * 2:  # stopped
                return
            if self._armed_until and time.monotonic() > self._armed_until:
                self._armed_until = 0.0
                self.on_event("timeout", "")
            if self.paused():
                phrase = []
                pre.clear()
                continue
            frame = np.frombuffer(buf, np.int16).astype(np.float32)
            frame -= frame.mean()  # the mic has a DC offset
            rms = float(np.sqrt((frame**2).mean()))
            loud = rms > max(floor * 4, 300)
            if not phrase:
                if loud:
                    phrase, quiet = [*pre, frame], 0
                else:
                    floor = 0.95 * floor + 0.05 * rms
                    pre.append(frame)
                continue
            phrase.append(frame)
            quiet = 0 if loud else quiet + 1
            if quiet >= self.QUIET_END or len(phrase) >= self.MAX_FRAMES:
                if len(phrase) - quiet >= self.MIN_FRAMES:
                    # drop the trailing quiet (keep 0.15 s) so the length is about the speech itself
                    self._handle(np.concatenate(phrase[: len(phrase) - quiet + 5]) / 32768)
                phrase = []

    def _handle(self, audio):
        # whisper's own VAD cuts a lone short "Jynx" away; the phrase is already speech-only
        text = self.voice.transcribe(audio, vad=False)
        if self._armed_until:
            self._armed_until = 0.0
            if text:
                self.on_event("command", text)
            return
        command = split_wake(text)
        if command is None and len(audio) < 1.5 * 16000:
            # a lone "Jynx" is too short for whisper to guess; hint the word and listen again.
            # Not used on longer phrases: the hint makes whisper drop "Jynx" from "Jynx, open Firefox".
            command = split_wake(self.voice.transcribe(audio, hotwords="Jynx", vad=False))
        if command:
            self.on_event("command", command)
        elif command == "":
            self._armed_until = time.monotonic() + self.ARMED_SECONDS
            self.on_event("wake", "")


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
.approval { border: 1px solid #e0262b; border-radius: 6px; padding: 10px; background: #160c0c; }
.approval .who { color: #e0262b; }
.cmd { color: #ffb4a8; background: #0a0606; padding: 4px 6px; }
.inputbar { padding: 10px; background: #120b0b; border-top: 1px solid #2a1c1b; }
entry { background: #0a0606; color: #f1dfdc; border: 1px solid #423735; }
button.recording, button.suggested-action, button.on { background: #e0262b; color: #0a0606; }
button.muted { color: #e0262b; }
"""


def run_gui(background=False):
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, GLib, Gtk

    voice = Voice()
    state = {"session": load_session(), "recording": False, "mode": "idle", "t": 0.0, "cpu": read_cpu(), "started": False, "locked": True, "fails": 0}

    def build(app):
        if state["started"]:  # already running: SUPER+A just brings it forward
            app.get_windows()[0].present()
            return
        state["started"] = True
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        win = Adw.ApplicationWindow(application=app, title="Jynx", default_width=480, default_height=680)
        stats = Gtk.Label()
        stats.add_css_class("stats")
        header = Adw.HeaderBar(title_widget=stats)
        new_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New chat")
        wake_btn = Gtk.ToggleButton(icon_name="media-record-symbolic", tooltip_text='Wake word: say "Jynx" (Ctrl+W)')
        mute_btn = Gtk.ToggleButton(tooltip_text="Mute Jynx's voice (Ctrl+M)")
        header.pack_start(new_btn)
        header.pack_end(mute_btn)
        header.pack_end(wake_btn)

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

        # lock screen: nothing reaches Claude (my account) until the Jynx password is entered
        lock = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER, margin_start=48, margin_end=48)
        lock_title = Gtk.Label()
        lock_title.add_css_class("mode")
        pw = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Password")
        pw2 = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Confirm password", visible=not has_password())
        lock_msg = Gtk.Label(wrap=True)
        lock_msg.add_css_class("who")
        unlock_btn = Gtk.Button(label="Unlock" if has_password() else "Set password")
        unlock_btn.add_css_class("suggested-action")
        for w in (lock_title, pw, pw2, unlock_btn, lock_msg):
            lock.append(w)
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        stack.add_named(lock, "lock")
        stack.add_named(body, "chat")
        lock_btn = Gtk.Button(icon_name="system-lock-screen-symbolic", tooltip_text="Lock Jynx (Ctrl+L)")
        header.pack_start(lock_btn)

        view = Adw.ToolbarView(content=stack)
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
            if text is None:
                text = 'ONLINE · SAY "JYNX"' if mode == "idle" and wake_btn.get_active() else MODES[mode][0]
            mode_lbl.set_text(f"● {text}")
            busy = mode == "thinking"
            for w in (entry, send_btn):
                w.set_sensitive(not busy and not state["recording"])
            mic.set_sensitive(not busy)

        def set_mute(muted):
            set_flag("muted", muted)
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
            append(box)

        def append(widget):
            msgs.append(widget)
            adj = scroller.get_vadjustment()
            GLib.timeout_add(50, lambda: adj.set_value(adj.get_upper()) or False)

        def add_approval(denials):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("approval")
            title = Gtk.Label(label="JYNX NEEDS YOUR OK", xalign=0)
            title.add_css_class("who")
            card.append(title)
            for d in denials:
                cmd = Gtk.Label(label=describe(d), wrap=True, xalign=0, selectable=True)
                cmd.add_css_class("cmd")
                card.append(cmd)
            buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            deny = Gtk.Button(label="Deny")
            allow = Gtk.Button(label="Allow once")
            allow.add_css_class("suggested-action")
            buttons.append(deny)
            buttons.append(allow)
            card.append(buttons)

            def decide(ok):
                buttons.set_sensitive(False)
                title.set_text("ALLOWED" if ok else "DENIED")
                if ok:
                    send("Approved, go ahead.", allow=approval_rules(denials))
                else:
                    send("No, don't do that.")

            allow.connect("clicked", lambda _: decide(True))
            deny.connect("clicked", lambda _: decide(False))
            append(card)

        def set_locked(locked):
            state["locked"] = locked
            stack.set_visible_child_name("lock" if locked else "chat")
            for w in (new_btn, lock_btn, wake_btn, mute_btn):
                w.set_visible(not locked)
            lock_title.set_text("● JYNX LOCKED" if has_password() else "● CREATE A JYNX PASSWORD")
            pw.set_text("")
            pw2.set_text("")
            lock_msg.set_text("")
            (pw if locked else entry).grab_focus()

        def on_unlock(*_):
            if not has_password():
                if len(pw.get_text()) < 6 or pw.get_text() != pw2.get_text():
                    lock_msg.set_text("Use 6+ characters and type it the same twice.")
                    return
                set_password(pw.get_text())
                pw2.set_visible(False)
                unlock_btn.set_label("Unlock")
            elif not check_password(pw.get_text()):
                state["fails"] += 1
                pw.set_text("")
                lock_msg.set_text(f"Wrong password ({state['fails']}).")
                if state["fails"] >= 3:  # slow down guessing
                    unlock_btn.set_sensitive(False)
                    GLib.timeout_add_seconds(30, lambda: unlock_btn.set_sensitive(True) or False)
                return
            state["fails"] = 0
            set_locked(False)

        def send(text, allow=()):
            text = text.strip()
            if not text or state["locked"]:
                return
            entry.set_text("")
            add(text, "me")
            set_mode("thinking")

            def work():
                reply, sid, denials = ask(text, state["session"], allow)
                state["session"] = sid
                save_session(sid)
                GLib.idle_add(done, reply, denials)

            threading.Thread(target=work, daemon=True).start()

        def done(reply, denials):
            add(reply, "jynx")
            if denials:
                add_approval(denials)
                win.present()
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

        def on_wake_event(kind, text):
            def ui():
                if state["locked"]:  # wake word only shows the lock screen
                    if kind != "timeout":
                        win.present()
                elif kind == "wake":
                    win.present()
                    set_mode("listening", "LISTENING · SAY YOUR COMMAND")
                elif kind == "command":
                    win.present()
                    send(text)
                elif state["mode"] == "listening" and not state["recording"]:  # timeout
                    set_mode("idle")

            GLib.idle_add(ui)

        # don't listen to Jynx's own voice, or while busy / using the mic button
        wake = WakeListener(voice, on_wake_event, lambda: state["recording"] or state["mode"] in ("thinking", "speaking"))

        def set_wake(on):
            set_flag("wake-off", not on)
            (wake_btn.add_css_class if on else wake_btn.remove_css_class)("on")
            wake.start() if on else wake.stop()
            if state["mode"] == "idle":
                set_mode("idle")

        def on_close(_):
            if wake_btn.get_active():  # keep listening for "Jynx" in the background
                win.set_visible(False)
                return True
            wake.stop()
            app.quit()  # also ends a --background (held) app
            return False

        def on_new(_):
            state["session"] = None
            save_session(None)
            for child in list(msgs):
                msgs.remove(child)
            add("New chat. What's up?", "jynx")

        def toggle(btn):
            return Gtk.CallbackAction.new(lambda *_: btn.set_active(not btn.get_active()) or True)

        entry.connect("activate", lambda e: send(e.get_text()))
        send_btn.connect("clicked", lambda _: send(entry.get_text()))
        mic.connect("clicked", on_mic)
        click = Gtk.GestureClick()
        click.connect("released", on_mic)
        orb.add_controller(click)
        new_btn.connect("clicked", on_new)
        pw.connect("activate", on_unlock)
        pw2.connect("activate", on_unlock)
        unlock_btn.connect("clicked", on_unlock)
        lock_btn.connect("clicked", lambda _: set_locked(True))
        mute_btn.connect("toggled", lambda b: set_mute(b.get_active()))
        wake_btn.connect("toggled", lambda b: set_wake(b.get_active()))
        win.connect("close-request", on_close)
        keys = Gtk.ShortcutController()
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string("<Control>m"), action=toggle(mute_btn)))
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string("<Control>w"), action=toggle(wake_btn)))
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string("<Control>l"), action=Gtk.CallbackAction.new(lambda *_: set_locked(True) or True)))
        win.add_controller(keys)

        mute_btn.set_active(flag("muted"))
        set_mute(flag("muted"))
        wake_btn.set_active(not flag("wake-off"))
        set_wake(not flag("wake-off"))
        orb.add_tick_callback(tick)
        update_stats()
        GLib.timeout_add_seconds(2, update_stats)
        set_mode("idle")
        add('Hey! Type to me, click the orb, or just say "Jynx".', "jynx")
        set_locked(True)
        if not background:
            win.present()

    app = Adw.Application(application_id="io.github.sahan8.Jynx")
    app.connect("activate", build)
    if background:
        app.hold()  # stay alive with the window hidden
    app.run([])


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--background"]:
        run_gui(background=True)
    elif args:
        if not has_password():
            sys.exit("Set a Jynx password first: open the app (SUPER+A).")
        if not check_password(getpass.getpass("Jynx password: ")):
            sys.exit("Wrong password.")
        reply, sid, denials = ask(" ".join(args), load_session())
        save_session(sid)
        print(reply)
        for d in denials:
            print(f"\n(needs your OK: {describe(d)}. Approve it in the Jynx app or terminal.)")
    else:
        run_gui()
