# Jynx

My own Jarvis-style assistant for Arch Linux + Hyprland, built on [Claude Code](https://claude.com/claude-code).
Say **"Jynx"** or press **SUPER+A**: type or talk to it, and it answers out loud and does PC tasks.
Or message it from the Claude mobile app and get notifications on my phone.

## How it works

```
SUPER+A ──────> Jynx app (app/jynx.py, GTK4)
                  🎤 mic ─> pw-record ─> faster-whisper (local) ─> text ─┐
                  ⌨  typed text ───────────────────────────────────────┤
                                                                        ▼
SUPER+CTRL+A ─> kitty ─────────────────────────────> Claude Code (in this folder)
📱 Claude app ─> Remote Control (phone/) ──────────>   ├─ CLAUDE.md              personality + PC commands
                                                       └─ .claude/settings.json  commands allowed without asking
                  🔊 reply ─> piper (local) ─> pw-play
```

## Progress

### Step 1: Text assistant ✅
- [x] Jynx in a Red Japan-themed kitty window (now SUPER+CTRL+A)
- [x] `CLAUDE.md`: casual-friend personality and PC commands (windows, media, volume, brightness, screenshots, lock)
- [x] `.claude/settings.json`: safe commands allowed; `sudo` and `rm -rf` blocked
- [x] Keybind in `hypr/jynx.lua`

### Step 2: Phone control + notifications (Claude mobile app) ✅
No Telegram or extra bot: it uses Claude Code's built-in Remote Control.
- [x] SUPER+A window starts with `--remote-control Jynx-PC`, so it can be continued from the Claude app
- [x] `phone/jynx-remote.service`: always-on Remote Control server, so the phone reaches Jynx even with no window open
- [x] `CLAUDE.md`: Jynx sends push notifications to my phone when long tasks finish, something fails, or it needs approval
- [x] Enable Remote Control once and install the service (see Setup)
- [x] Test: command from phone runs on the PC
- [ ] Test: push notification arrives on the phone

### Step 3: Desktop app + voice ✅
- [x] `app/jynx.py`: floating GTK4 chat window, Red Japan theme, opens on SUPER+A (single window)
- [x] Brain: `claude -p --resume` in this folder, so the app shares Jynx's personality and permissions; chat continues across restarts
- [x] 🎤 Click the mic, talk, click again: speech-to-text with `faster-whisper` (runs locally, offline)
- [x] 🔊 Spoken replies with `piper` (voice `en_US-ryan-medium`, runs locally); speaker button turns it off
- [x] CLI: `bin/jynx "message"` asks from any terminal
- [x] Tests: `tests/test_jynx.py`

### Step 4: Jarvis-style HUD + mute ✅
- [x] Arc-reactor orb (cairo): rotating rings and a pulsing core that show ONLINE / LISTENING / PROCESSING / SPEAKING
- [x] Click the orb to talk; HUD chat in JetBrains Mono; live clock, CPU and RAM in the title bar
- [x] Mute button + **Ctrl+M**; mute is remembered next time the app opens

### Step 5: Wake word + approvals ✅
- [x] Say **"Jynx, open Firefox"**, or "Jynx" … then the command. Window pops up and does it
- [x] How: always-on mic cuts speech into phrases by loudness; local whisper checks each phrase for "Jynx"
  (a lone short "Jynx" gets a second check with a word hint). Nothing is recorded or sent anywhere
- [x] Pauses while Jynx is talking/thinking so it doesn't hear itself; wake button + **Ctrl+W** to turn it off (mic fully off)
- [x] Closing the window keeps Jynx listening in the background; starts hidden at login (`bin/jynx --background`)
- [x] Approval card: when Jynx is blocked, it shows the exact command with **Allow once** / **Deny**.
  Allow passes exact-match rules for that one run only; `sudo`, `rm -rf` and reading `~/.ssh` stay blocked
- [x] Tests: wake word parsing, listener phrase cutting, approval rules

### Step 6: Password lock ✅
- [x] App opens on a lock screen; first run creates a Jynx password, then nothing reaches Claude until it's entered
- [x] Stored as a salted scrypt hash in `~/.config/jynx/password` (mode 600); 3 wrong tries = 30 s wait
- [x] Lock again with the lock button or **Ctrl+L**; wake word only shows the lock screen while locked
- [x] `bin/jynx "message"` asks for the same password. Forgot it? Delete that file and set a new one

### Ideas ⏳
- [ ] Custom wake word model (openWakeWord) for lower CPU use
- [ ] Sinhala voice

## Setup

1. Install Claude Code and log in.
2. `git clone git@github.com:sahan8/jynx-.git ~/Projects/jynx`
3. `./setup.sh`: Python venv + voice (about 700 MB; the speech model downloads on first mic use).
4. Add the binds and window rule from `hypr/jynx.lua` to `~/.config/hypr/custom.lua`, then `hyprctl reload`.
5. Press SUPER+A for the app, SUPER+CTRL+A for the terminal.
6. Phone: run `claude remote-control` once in `~/Projects/jynx` and answer `y`, press Ctrl+C,
   then `bash phone/install.sh`. Open the **Code** tab in the Claude mobile app and pick **Jynx**.

## Safety

Jynx runs real commands on this PC. Only the commands in `.claude/settings.json` run without asking; everything else asks first.
Secrets (`.env`, tokens), voice recordings and models are git-ignored. Mic audio never leaves the PC: it is turned into text locally and the recording is deleted right away. Never start it with `--dangerously-skip-permissions`.
