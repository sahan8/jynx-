-- Add to ~/.config/hypr/custom.lua, then `hyprctl reload`.
-- Opens Claude Code in the jynx folder so CLAUDE.md (Jynx's personality) and .claude/settings.json apply.
-- --remote-control: this window can also be continued from the Claude mobile app.
-- CLAUDE_TERM=1 tells ~/.bashrc_custom to skip the fastfetch banner.
hl.bind("SUPER + A", hl.dsp.exec_cmd("kitty --class jynx --title Jynx -d ~/Projects/jynx env CLAUDE_TERM=1 bash -ic 'claude --remote-control Jynx-PC'"),{ description = "Open Jynx (Claude Code assistant)" })
