# Jynx

My own Jarvis-style assistant for Arch Linux + Hyprland, built on [Claude Code](https://claude.com/claude-code).
Press **SUPER+A** to chat with Jynx and give it PC tasks, or message it from the Claude mobile app
and get notifications on my phone. Coming next: a desktop app and voice.

## How it works

```
SUPER+A ──> kitty ──> Claude Code (in this folder)
                         ├─ CLAUDE.md               Jynx's personality + the PC commands it knows
                         └─ .claude/settings.json   commands Jynx may run without asking
```

## Progress

### Step 1: Text assistant ✅
- [x] SUPER+A opens Jynx in a Red Japan-themed kitty window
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

### Desktop app ⏳
- [ ] Jynx GUI window (GTK4, Red Japan theme) for text chat

### Step 3: Voice ⏳
- [ ] Push-to-talk speech-to-text with `whisper.cpp` (runs locally)
- [ ] Spoken replies with `piper` (runs locally)
- [ ] Wake word: say "Jynx" to start listening

## Setup

1. Install Claude Code and log in.
2. `git clone git@github.com:sahan8/jynx-.git ~/Projects/jynx`
3. Add the bind from `hypr/jynx.lua` to `~/.config/hypr/custom.lua`, then `hyprctl reload`.
4. Press SUPER+A.
5. Phone: run `claude remote-control` once in `~/Projects/jynx` and answer `y`, press Ctrl+C,
   then `bash phone/install.sh`. Open the **Code** tab in the Claude mobile app and pick **Jynx**.

## Safety

Jynx runs real commands on this PC. Only the commands in `.claude/settings.json` run without asking; everything else asks first.
Secrets (`.env`, tokens) and voice recordings are git-ignored. Never start it with `--dangerously-skip-permissions`.
