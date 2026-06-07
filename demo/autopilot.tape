# Parallel autopilot + chat.
# Shows /start in the background, [auto] status lines interleaved with chat,
# and /stop to bail out early.

Output autopilot.gif

Set Shell "zsh"
Set FontSize 14
Set Width 1200
Set Height 800
Set Theme "Dracula"
Set TypingSpeed 35ms

Type "xinfluencer"
Enter
Sleep 2s

# Kick off autopilot for a short window
Type "/start 10m"
Enter
Sleep 6s

# Chat while autopilot is running
Type "what's the worst thing you've seen so far?"
Enter
Sleep 8s

Type "/status"
Enter
Sleep 4s

Type "/stop"
Enter
Sleep 2s

Type "/quit"
Enter
Sleep 1s
