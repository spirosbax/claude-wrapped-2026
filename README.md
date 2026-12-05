# Claude Wrapped 2026, Christmas edition

Your year with Claude Code as a Spotify-Wrapped-style story: one command reads Claude Code's own files on
your computer and opens an animated page with your numbers.

```sh
git clone --depth 1 --branch v0.2.0 https://github.com/spirosbax/claude-wrapped-christmas && python3 claude-wrapped-christmas/wrapped.py
```

Needs macOS, Linux or WSL, git and Python 3. `wrapped.py` is one readable Python file, standard library
only, with no network calls: read it before you run it. Options go at the end: `... wrapped.py --name Ada`.

## What it shows

- **Prompts:** how many, on how many days, your longest streak, best day, hottest month, busiest hour,
  latest night, favourite weekday.
- **Tokens:** yours and your crew's, how much came from cache, how much Claude wrote, by hour, by model.
- **Your crew:** sub-agents (how many, most running at once and when, busiest day, typical run) and
  scripted runs.
- **Your taste:** top file types ("genres"), MCP servers and plugins ("artists"), skills, slash commands.
- **How you type:** swears (masked, f\*ck), "please" and "thanks", questions, prompt length, words typed,
  and the books you could have written with them.
- **What got built:** lines added and removed, pull requests, longest session, how much of your year went
  to your top project.

## Privacy

- It runs only on your computer. `wrapped.py` is one readable file, Python standard library only, and makes
  no network calls. Read it before you run it.
- Nothing is uploaded. The page is a file in your home folder: `~/claude-wrapped-<year>.html`.
- The page is made to be shared. It holds numbers, dates, times, model names and file types, and never
  your project or folder names, words from your prompts, paths or machine names.
- Skills, plugins, MCP servers and slash commands are named only when they are publicly known: Claude
  Code's built-ins and a short hand-kept list at the top of `wrapped.py` (Notion, GitHub, Playwright,
  Anthropic's skills and similar). Everything else shows as a count: "17 private ones".
- `python3 wrapped.py --self-test` checks that a made-up private project, skill, server and word never
  reach the page.
- The page loads its font from Google Fonts. No data goes with that request.

## Options

```
python3 wrapped.py                 build the page and open it
python3 wrapped.py --json          print the numbers only
python3 wrapped.py --demo          the page with a made-up person
python3 wrapped.py --name Ada      the name on the page (default: your first name from git config)
python3 wrapped.py --year 2025     another year (default: this year)
python3 wrapped.py --self-test     check the counting and privacy rules on tiny made-up logs
```

It uses `CLAUDE_CONFIG_DIR` if you set one, else `~/.claude`. The page itself is `docs/index.html`; with
no numbers in it, it is the homepage: the command, then a made-up person's Wrapped.

## How it counts

- **You** are the sessions you typed in: the CLI (when the session has at least one prompt in
  `history.jsonl`), the desktop app and other interactive apps.
- **Your crew** is sub-agents (logs under `subagents/`, older `agent-*.jsonl` logs, sidechain rows) plus
  scripted sessions (`claude -p` and the SDKs, and CLI sessions nobody typed in).
- **Prompts per day** take the bigger of two sources: `history.jsonl` (what you typed) and your own
  session logs.
- **Tokens** are input + output + cache read + cache write, counted once per message, even when a resumed
  or forked session repeats it.
- **Most at once** is the largest number of sub-agent runs that overlapped in time.
- Days and hours are in your computer's time zone.
- Claude Code deletes session logs after 30 days unless you raise `cleanupPeriodDays` in its settings.
  `history.jsonl` keeps the whole year, so prompt counts cover the year, while tokens, tool calls,
  sub-agents and lines cover only the days whose logs still exist. The page says which days those are.

## Credit

Inspired by and partly adapted from [claude-wrapped](https://github.com/cszach/claude-wrapped) by
Zach Nguyen (MIT licence), a terminal Wrapped with lovely pixel art: its prompt detection, project names,
line counts and active-time rules are reused in `wrapped.py`, with its licence notice next to that code.
