# Installing xinfluencer

A complete walkthrough from "I just heard about this" to "Vex is cleaning my feed". Should take under 5 minutes if you already have Python.

---

## 1. Prerequisites

| What | Version | Why |
| --- | --- | --- |
| Python | **3.10 or newer** | Uses 3.10+ syntax (`X \| None`, `match`/`case`) |
| pip | any recent | Comes with Python |
| Disk space | ~500 MB | Mostly Chromium for Playwright |
| OS | macOS, Linux, Windows | Tested on macOS + Linux. Windows works but `prompt_toolkit` rendering varies. |
| Claude API key | required | Get one at https://console.anthropic.com/ |
| X / Twitter account | required | The agent operates on your real account |

Check your Python:

```bash
python3 --version   # must print 3.10.x or higher
```

If it's older, install a newer Python (`brew install python@3.12`, `apt install python3.12`, etc.) before continuing.

---

## 2. Get the code

```bash
git clone https://github.com/lordx64/xinfluencer.git
cd xinfluencer
```

(If you have a tarball or zip instead, just extract it and `cd` in.)

---

## 3. Install — pick one

### Option A — Plain pip (most users)

```bash
python3 -m venv .venv
source .venv/bin/activate         # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .                  # installs the `xinfluencer` command
```

### Option B — Dev install (you plan to hack on it)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e ".[dev]"
pre-commit install                # enables gitleaks/semgrep/pip-audit on commit
```

### Option C — pipx (system-wide, isolated)

```bash
pipx install -e .
```

> **Why a venv?** xinfluencer pulls in Playwright, Anthropic SDK, and friends. Installing into the system Python tends to bite you later. Use a venv (or pipx).

---

## 4. Install the Chromium browser binary

Playwright needs its own copy of Chromium. This is a one-time download (~170 MB):

```bash
playwright install chromium
```

If you're on Linux and Playwright complains about missing libraries, run:

```bash
playwright install-deps chromium    # may require sudo
```

---

## 5. Verify the install

```bash
xinfluencer --version
```

Should print `xinfluencer v0.1.0`. If the command isn't found, your venv probably isn't active — re-run `source .venv/bin/activate`.

---

## 6. First run

Just type:

```bash
xinfluencer
```

You'll see the splash and drop into a session with Vex. Vex will walk you through the setup the first time:

1. **`/init`** — Vex will ask for your Claude API key. Paste it; it's saved to `~/.xinfluencer/config.json` with `chmod 600`. The key is never transmitted anywhere except to `api.anthropic.com`.
2. **`/interests`** — Vex will ask what topics you want **more** of, what you want **less** of, and any free-text context (e.g. "I'm a backend engineer in Berlin").
3. **`/login`** — Vex navigates the embedded Chromium tab to `x.com/login`. Log in (with 2FA if you have it), and Vex waits until you reach `/home`. The session is saved to `~/.xinfluencer/browser_data/` — your password is never read or stored.
4. **`/start 4h`** — Hand off to autonomous mode for 4 hours (or `/start infinite`).

After the first run, future sessions skip straight to step 4.

---

## 7. Where things live

```
~/.xinfluencer/
├── config.json              # api key + model preference (chmod 600)
├── interests.json           # your topic preferences
├── follow_suggestions.json  # accounts Vex thinks you should follow
├── chat_history.txt         # prompt-toolkit history (so ↑ recalls past prompts)
├── memory/                  # Vex's persistent memory across sessions
│   ├── MEMORY.md
│   ├── boss_profile.md
│   ├── accounts_seen.md
│   └── ...
└── browser_data/            # Playwright Chromium profile (X cookies live here)
```

You can wipe any of these by hand. Wiping `browser_data/` is the same as `/logout`. Wiping `memory/` resets Vex to amnesiac mode.

To relocate everything, set `XINFLUENCER_HOME` before running:

```bash
XINFLUENCER_HOME=/tmp/xinf-test xinfluencer
```

---

## 8. Updating

```bash
cd /path/to/xinfluencer
git pull
pip install -r requirements.txt --upgrade
pip install -e . --upgrade
playwright install chromium    # only needed if Playwright version bumped
```

Your config, interests, and memory in `~/.xinfluencer/` are untouched by updates.

---

## 9. Uninstalling

```bash
pip uninstall xinfluencer
rm -rf ~/.xinfluencer        # only if you also want to wipe your data
```

---

## 10. Troubleshooting

**`xinfluencer: command not found`**
Your venv isn't active. `source .venv/bin/activate` (Linux/macOS) or `.venv\Scripts\activate` (Windows). If you used `pipx`, ensure `~/.local/bin` is on your `PATH`.

**`playwright._impl._errors.Error: Executable doesn't exist`**
You skipped `playwright install chromium`. Run it.

**`anthropic.AuthenticationError: invalid x-api-key`**
Your key is wrong, revoked, or you pasted it with extra whitespace. Re-run and type `/init` inside the session.

**Browser opens but Vex says "not logged in" forever**
X may have changed its DOM, or you have a region-specific X variant we haven't tested. Try logging in manually — once `/home` loads with your timeline, Vex should detect it. If it doesn't, file an issue with your X locale.

**Vex is acting weirdly cautious / not liking anything**
Check `/status` — empty `likes` will make Vex very conservative. Run `/interests` again and add specific phrases ("mechanistic interpretability" is better than just "AI").

**"Rate limit exceeded" from Anthropic**
You're hammering the API. Drop your model to a smaller variant in `~/.xinfluencer/config.json` (e.g. `claude-haiku-4-5-20251001`) or wait and retry.

**Chromium consumes a ton of RAM in long sessions**
Expected — Chromium isn't cheap. Use `--headless` if you don't need to watch what Vex is doing. Expect 400–800 MB resident.

**X starts asking for CAPTCHAs / temporarily locks the account**
You're moving faster than a human. Stop the agent, wait a few hours, and when you resume, run for shorter sessions (1–2 hours) until your account regains trust.

---

## 11. Security notes

- The API key is stored locally with mode 0600; only your user can read it.
- The browser session lives in a directory only your user can read.
- No telemetry, no analytics, no phone-home.
- Pre-commit hooks (`gitleaks`, `semgrep`, `pip-audit`) ship in this repo — `pre-commit install` to enable them if you're contributing.
- A weekly OSV scanner workflow runs in CI and opens an issue if any new advisory affects our deps.

Read [SECURITY.md](SECURITY.md) (if/when added) for the disclosure process. For now, security reports go to GitHub Issues with the `security` label.
