# Recording demos

We ship the **VHS** tape scripts in this directory so anyone can regenerate
the animated GIFs used in the project README. We don't commit the GIFs
themselves — they're regenerated on demand.

## One-time setup

[VHS](https://github.com/charmbracelet/vhs) is a tool from Charm that records
terminal sessions into GIFs from declarative `.tape` files. Install it:

```bash
# macOS
brew install vhs

# Linux / other
go install github.com/charmbracelet/vhs@latest
```

You'll also need a real, installed `xinfluencer` so the demos can actually run:

```bash
pip install -e ..
playwright install chromium
```

## Render everything

```bash
make all          # if you have GNU make
# or, one by one:
vhs hero.tape
vhs slash.tape
vhs chat.tape
vhs autopilot.tape
```

Each tape writes a `.gif` next to itself. The project README references them
at `docs/img/<name>.gif` — move them there to update the docs:

```bash
mkdir -p ../docs/img
mv *.gif ../docs/img/
```

## What each tape shows

| tape | what it shows |
| --- | --- |
| `hero.tape` | the top-of-README demo: splash, slash menu, a quick chat with Vex |
| `slash.tape` | typing `/` and navigating the autocomplete menu |
| `chat.tape` | a single chat turn with streamed thinking + typewritten reply |
| `autopilot.tape` | `/start` in the background, chat interleaved with `[auto]` lines, `/stop` |

## Notes for contributors

- Keep each demo under ~20 seconds — README GIFs over a few MB get throttled.
- Use the same theme (`Dracula`) and font size across tapes so they look like
  one product.
- For demos that need a logged-in X session, use a throwaway account or run
  with `--dry-run` so we don't surface real timeline content.
