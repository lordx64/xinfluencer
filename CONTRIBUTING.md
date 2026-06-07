# Contributing to xinfluencer

Thanks for considering a contribution! This project is alpha — there's plenty of low-hanging fruit.

## Dev setup

```bash
git clone https://github.com/your-org/xinfluencer.git
cd xinfluencer
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
playwright install chromium
```

## Running locally

```bash
xinfluencer init       # configure your Claude key
xinfluencer login      # log into X once
xinfluencer start      # run the agent
```

## Code style

- `ruff format` and `ruff check --fix` before pushing
- Python 3.10+ syntax (match/case, `X | None`, etc.)
- Type hints on all public functions

## Pre-commit hooks

Set up once after cloning:

```bash
pip install pre-commit
pre-commit install
```

Hooks run on every commit:

- **gitleaks** — block secrets from landing
- **semgrep** — SAST with Python + security-audit + OWASP top-10 rules
- **pip-audit** — Python dep CVE scan
- **npm audit** — only fires if a JS lockfile exists
- **ruff** — lint + format

To run all hooks across all files: `pre-commit run --all-files`.

## CI security

- Every PR runs **Claude `/security-review`** via the Claude Code action — findings post as PR comments.
- A weekly **OSV scanner** workflow opens a GitHub issue if any new advisory affects our deps.

## Where things live

```
src/xinfluencer/
├── cli.py           # Typer entrypoint + subcommands
├── splash.py        # ASCII art + banners
├── config.py        # ~/.xinfluencer/config.json read/write
├── interests.py     # User interest model
├── auth.py          # First-time X login via Playwright
├── browser.py       # Persistent Chromium context wrapper
├── twitter.py       # All X-specific DOM selectors and actions
├── prompts.py       # The system prompt for the Claude agent
├── tools.py         # Anthropic tool-use definitions
├── agent.py         # The Claude agent loop
└── interactive.py   # Rich-based interactive REPL + live dashboard
```

## Things to be careful about

- **Don't add follow/unfollow/post/reply/DM actions.** This is a deliberate design constraint — the agent never acts on other people.
- **Don't lower the human-pacing delays.** They're there to keep users' accounts safe.
- **Selectors break.** X changes its DOM constantly. Prefer `data-testid` attributes over class names or text content. When you find a broken selector, fix it in `twitter.py` and add a comment with the date you saw it work.

## PR checklist

- [ ] Code passes `ruff check`
- [ ] You've manually run `xinfluencer start` against your own account for at least one minute
- [ ] No new dependencies without discussion
- [ ] README updated if you added a CLI command or changed behavior
