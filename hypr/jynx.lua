-- Add to ~/.config/hypr/custom.lua, then `hyprctl reload`.
-- Opens Claude Code in the jynx folder so CLAUDE.md (Jynx's personality) and .claude/settings.json apply.
-- CLAUDE_TERM=1 tells ~/.bashrc_custom to skip the fastfetch banner.
hl.bind("SUPER + A", hl.dsp.exec_cmd("kitty --class jynx --title Jynx -d ~/Projects/jynx env CLAUDE_TERM=1 bash -ic claude"), { description = "Open Jynx (Claude Code assistant)" })
