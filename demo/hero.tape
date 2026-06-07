# Hero demo — the GIF at the top of the project README.
# Renders to hero.gif.

Output hero.gif

Set Shell "zsh"
Set FontSize 14
Set Width 1200
Set Height 720
Set Theme "Dracula"
Set TypingSpeed 35ms
Set PlaybackSpeed 1.0

# Boot
Type "xinfluencer"
Enter
Sleep 2s

# Show the slash menu
Type "/"
Sleep 1500ms
Type@40ms "f"
Sleep 800ms
Tab
Sleep 800ms
Enter
Sleep 3s

# Ask Vex something
Type "look at my feed and tell me what's poisoning it"
Sleep 600ms
Enter
Sleep 6s

# Hand off to autopilot
Type "/start 30m"
Sleep 500ms
Enter
Sleep 4s

# Keep chatting while autopilot runs
Type "what are you focusing on right now?"
Sleep 500ms
Enter
Sleep 4s

# Stop autopilot
Type "/stop"
Enter
Sleep 2s

Type "/quit"
Enter
Sleep 1s
