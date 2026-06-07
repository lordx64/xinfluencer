# Slash autocomplete menu demo.
# Shows the popup that appears as soon as you type `/`, with navigation.

Output slash.gif

Set Shell "zsh"
Set FontSize 14
Set Width 1100
Set Height 620
Set Theme "Dracula"
Set TypingSpeed 60ms

Type "xinfluencer"
Enter
Sleep 2s

# Open the menu
Type "/"
Sleep 1500ms

# Browse with arrows
Down
Sleep 400ms
Down
Sleep 400ms
Down
Sleep 400ms
Up
Sleep 400ms

# Narrow it with a prefix
Type "in"
Sleep 1500ms

# Pick interests
Down
Sleep 400ms
Enter
Sleep 1500ms

# Bail out
Escape
Sleep 500ms
Type "/quit"
Enter
Sleep 800ms
