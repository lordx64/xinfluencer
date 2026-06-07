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
xinfluencer
```

That's it. You get a splash, then you're in an interactive session with Vex. It's a Claude wrapper with a few agent-specific slash commands — same shape as Claude Code, except Vex has hands on your X feed.

First run, Vex will walk you through setup. Subsequent runs, just talk:

```
you › look at the feed and tell me what's poisoning it
  ⤷ read_feed()
vex › four crypto shills, two rage-bait threads, one decent ml paper.
      i suppressed the worst three. boss, your timeline owes me hazard pay.

you › /start 4h
```

## Slash commands

| inside the session | what it does |
| --- | --- |
| `/init` | configure your Claude API key + model |
| `/login` | navigate this tab to X's login page; Vex waits until you reach /home |
| `/logout` | wipe the saved X session |
| `/interests` | edit what you want more of / less of |
| `/feed` | shortcut: "look at the feed and tell me what you see" |
| `/home` | jump to the For-You home feed |
| `/start [dur]` | hand off to autonomous re-training (`/start 4h`, `/start infinite`) |
| `/status` | show config + saved follow suggestions |
| `/clear` | wipe chat history (memory files are preserved) |
| `/help` | show this list |
| `/quit` | leave |

Power users: `xinfluencer --autorun 4h` skips chat and jumps straight into autonomous mode.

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

## Vex's memory

Vex has a persistent memory at `~/.xinfluencer/memory/`. It survives across sessions. Over time, Vex builds up:

- `MEMORY.md` — its own index of what it knows
- `boss_profile.md` — what it's learned about you beyond the official interests list
- `accounts_seen.md` — append-only log of high-signal authors it's come across
- `topic_log.md` — running tally of which dislikes keep reappearing in your feed
- `playbook.md` — its own notes on what queries work, which handles are always trash, etc.

You can read these files. You can edit them. They're just markdown — Vex treats them as ground truth at the start of every session.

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
