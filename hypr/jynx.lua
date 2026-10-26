-- Add to ~/.config/hypr/custom.lua, then `hyprctl reload`.

-- SUPER+A: Jynx desktop app (type or talk). Single instance: pressing again brings it forward.
hl.bind("SUPER + A", hl.dsp.exec_cmd("~/Projects/jynx/bin/jynx"), { description = "Open Jynx app (text + voice)" })

-- SUPER+CTRL+A: Jynx in the terminal (Claude Code in this folder, so CLAUDE.md and .claude/settings.json apply).
-- --remote-control: this window can also be continued from the Claude mobile app.
-- CLAUDE_TERM=1 tells ~/.bashrc_custom to skip the fastfetch banner.
hl.bind("SUPER + CTRL + A", hl.dsp.exec_cmd("kitty --class jynx --title Jynx -d ~/Projects/jynx env CLAUDE_TERM=1 bash -ic 'claude --remote-control Jynx-PC'"), { description = "Open Jynx in terminal" })

-- Start Jynx hidden at login so saying "Jynx" works any time
hl.on("hyprland.start", function ()
    hl.exec_cmd("~/Projects/jynx/bin/jynx --background")
end)

-- The app floats in the middle of the screen like a chat window
hl.window_rule({
    name = "jynx",
    match = {class = "io.github.sahan8.Jynx"},
    float = true,
    center = true,
    size = "480 680"
})
