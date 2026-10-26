# Jynx

My own Jarvis-style assistant for Arch Linux + Hyprland, built on [Claude Code](https://claude.com/claude-code).
Press **SUPER+A** to chat with Jynx and give it PC tasks. Coming next: control from my phone and voice.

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

### Step 2: Control from my phone ⏳
- [ ] Run `/remote-control` in the Jynx window and continue from the Claude mobile app
- [ ] Optional: Telegram bot forwarding messages to `claude -p`, locked to my Telegram user ID

### Step 3: Voice ⏳
- [ ] Push-to-talk speech-to-text with `whisper.cpp` (runs locally)
- [ ] Spoken replies with `piper` (runs locally)
- [ ] Wake word: say "Jynx" to start listening

## Setup

1. Install Claude Code and log in.
2. `git clone git@github.com:sahan8/jynx-.git ~/Projects/jynx`
3. Add the bind from `hypr/jynx.lua` to `~/.config/hypr/custom.lua`, then `hyprctl reload`.
4. Press SUPER+A.

## Safety

Jynx runs real commands on this PC. Only the commands in `.claude/settings.json` run without asking; everything else asks first.
Secrets (`.env`, tokens) and voice recordings are git-ignored. Never start it with `--dangerously-skip-permissions`.
