<div align="center">

```
                    ╦ ╦   ╦ ╔╗╔ ╔═╗ ╦   ╦ ╦ ╔═╗ ╔╗╔ ╔═╗ ╔═╗ ╦═╗
                     ╳   ║ ║║║ ╠╣  ║   ║ ║ ║╣  ║║║ ║   ║╣  ╠╦╝
                    ╩ ╩   ╩ ╝╚╝ ╚   ╩═╝ ╚═╝ ╚═╝ ╝╚╝ ╚═╝ ╚═╝ ╩╚═
                              re-train your For-You feed
```

# xinfluencer

**An AI agent that re-programs the X/Twitter recommendation algorithm — so your feed stops feeding you garbage and starts feeding you what you actually care about.**

> *"vex online. let's see what trash we're cleaning today."*
> — **Vex**, your feed's new personal trainer

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Playwright](https://img.shields.io/badge/playwright-chromium-45ba4b.svg)](https://playwright.dev/python/)
[![Powered by Claude](https://img.shields.io/badge/powered%20by-Claude-d97757.svg)](https://www.anthropic.com/claude)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#contributing)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#)

</div>

---

## Why?

You watched **one** street-fight video. Now your feed is street fights.
You clicked **one** rage-bait political post. Now it's all rage bait.

The For-You algorithm is a one-way ratchet: it's very fast to pollute, very slow to recover. **`xinfluencer` is the recovery tool.** It spins up a Claude-powered agent that drives a real Chromium browser on your account, scrolls your feed for hours, and surgically tells the algorithm:

- ❤️  **Like** the posts that match your real interests
- 🚫  **Not interested** on posts that match the topics you're trying to suppress
- 🔍  **Search** smart keywords to feed the algorithm fresh signal
- 👤  **Suggest** accounts worth following (it never follows for you — that's your call)

Leave it running on your laptop for a day or two. Come back to a feed that looks like the inside of your own head again.

## Meet Vex

The agent has a name. Vex is dry, opinionated, slightly weary, and ride-or-die loyal to you. It narrates the carnage as it cleans your feed — every batch, you get a one-liner like:

```
vex › eight tweets, six were ads. cleaned the worst three. one ml paper —
      liked. boss, your feed is in rough shape.
```

```
vex › i found a banger thread on rust async. liked it twice in spirit.
      saving the author.
```

```
vex › the fight content is back. murdering it on sight.
```

Screenshot it. Share it. Vex doesn't care.

## Features

- 🧠  **Claude-driven decisions** — every action is reasoned, not random
- 🎭  **Real browser, real session** — uses Playwright Chromium with your logged-in account
- 🔐  **Your credentials never touch us** — you log in once in the browser, the session cookie lives only on your machine
- ⚡  **CLI-first, fun to use** — ASCII splash, interactive REPL, live Rich dashboard
- 🚫  **Doesn't follow / unfollow anyone** — by design, the agent surfaces suggestions for you to act on
- ⏱  **Run for an hour, a day, or infinitely** — set it and forget it
- 🔍  **Smart keyword search** — Claude expands your stated interests into dozens of search queries
- 🐢  **Human-paced** — randomized delays so X doesn't think you're a bot

## Install

```bash
git clone https://github.com/your-org/xinfluencer.git
cd xinfluencer
pip install -e .
playwright install chromium
```

## Quick start

```bash
# 1. One-time setup — stores your Claude API key in ~/.xinfluencer/config.json
xinfluencer init

# 2. One-time login — opens a Chromium window, you log into X manually
xinfluencer login

# 3. Tell the agent what you care about (and what you don't)
xinfluencer interests

# 4. Send it
xinfluencer start
```

That's it. The CLI is fully interactive — you can also just run `xinfluencer` and follow the prompts.

## How it works

```
┌──────────────────────────────────────────────────────────────────┐
│                                                                  │
│   you ──► CLI ──► Claude agent ──► Playwright ──► x.com         │
│                        ▲                              │          │
│                        │                              │          │
│                        └────── tweet content ◄────────┘          │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

1. The CLI opens Chromium with your saved X session
2. Every few seconds, the agent reads the visible tweets from the DOM
3. Tweet text + author + your stated interests get sent to Claude
4. Claude calls tools (`like`, `not_interested`, `scroll`, `search`, `suggest_follow`) for each visible post
5. The browser executes the actions with human-like delays
6. Loop until the timer runs out or you Ctrl-C

## Safety / honesty

- This tool **automates your real account**. X's ToS is ambiguous about personal automation — read it. You're responsible for your account.
- We use long randomized delays (3–12 seconds between scrolls, plus think-time on each tweet) to stay below X's anti-automation heuristics, but nothing is guaranteed.
- The agent **does not post, follow, unfollow, retweet, or reply.** It only consumes content and signals preference. This is intentional — those actions affect other people.
- Your Claude API key and your X session cookie live exclusively on your machine in `~/.xinfluencer/`.

## CLI reference

| Command | What it does |
| --- | --- |
| `xinfluencer init` | Configure your Claude API key + model preference |
| `xinfluencer login` | Open Chromium and let you log into X — session is saved |
| `xinfluencer interests` | Edit the topics you want **more** of and topics you want **less** of |
| `xinfluencer start` | Begin a re-training session (interactive — asks duration) |
| `xinfluencer start --duration 4h` | Non-interactive — run for 4 hours |
| `xinfluencer start --duration infinite` | Run until killed |
| `xinfluencer status` | Show config, last run stats, follow suggestions |
| `xinfluencer logout` | Wipe the saved browser session |

## Contributing

PRs welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Good first issues:

- Add support for Firefox/Safari via Playwright
- Better selectors for X's mobile DOM
- Persist a per-session report (markdown) of everything the agent did
- A "dry run" mode that logs decisions without clicking anything

## License

MIT — see [LICENSE](LICENSE).

---

<sub>Not affiliated with X Corp, Twitter, or Anthropic. Use at your own risk.</sub>
