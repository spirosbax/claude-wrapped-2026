#!/usr/bin/env python3
"""Claude Wrapped, Christmas edition: your year with Claude Code, counted on your own computer.

It reads Claude Code's files in ~/.claude (history.jsonl and projects/**/*.jsonl), counts,
puts the counts into docs/index.html and opens the result in your browser.

- Standard library only, Python 3.9+. This script makes no network calls.
- What you typed never leaves this computer, and the page is safe to share: it holds numbers, times,
  model names and file types, never project names, words from your prompts or paths. Skills, plugins
  and slash commands are named only when they are publicly known; the rest are counted.

Usage:
  python3 wrapped.py                 build ~/claude-wrapped-<year>.html and open it
  python3 wrapped.py --json          print the data only
  python3 wrapped.py --demo          open the page with a made-up person
  python3 wrapped.py --name Ada --year 2026
  python3 wrapped.py --self-test     check the counting rules on tiny made-up logs

Who is who:
  You  = sessions you typed in: entrypoint `cli` (with at least one prompt in history.jsonl),
         `claude-desktop`, and other interactive apps.
  Crew = sub-agent logs (`/subagents/`, `agent-*.jsonl`, `isSidechain` rows) and scripted
         sessions (`sdk-*` entrypoints, and `cli` sessions nobody typed in).
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import webbrowser
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "docs" / "index.html"  # also the demo homepage
DATA_BLOCK = re.compile(r'(<script id="wrapped-data" type="application/json">)(.*?)(</script>)', re.S)

# Typed-text stats (same lists as the checked scripts this was built from).
SWEARS = ["fuck", "fucking", "shit", "damn", "wtf", "crap", "hell", "bullshit", "ass", "bloody", "goddamn",
          "jesus", "fml", "omg"]
MASK = {"fuck": "f*ck", "fucking": "f*cking", "shit": "sh*t", "damn": "d*mn", "crap": "cr*p", "hell": "h*ll",
        "bullshit": "bullsh*t", "ass": "*ss", "bloody": "bl**dy", "goddamn": "godd*mn"}
SLASH_CMD = re.compile(r"/[\w:.-]+$")  # /rename, /plugin:skill; not a prompt that starts with a path
PLACEHOLDER = re.compile(r"\[(?:Pasted text|Pasted image|Image)[^\]]*\]")
EXT = {".py": "Python", ".md": "Markdown", ".html": "HTML", ".tsx": "TSX", ".jsx": "JSX", ".sh": "Shell",
       ".css": "CSS", ".scss": "CSS", ".json": "JSON", ".ts": "TypeScript", ".js": "JavaScript", ".mjs": "JavaScript",
       ".yaml": "YAML", ".yml": "YAML", ".txt": "Text", ".go": "Go", ".rs": "Rust", ".java": "Java", ".rb": "Ruby",
       ".swift": "Swift", ".kt": "Kotlin", ".c": "C", ".h": "C", ".cpp": "C++", ".sql": "SQL", ".toml": "TOML",
       ".vue": "Vue", ".svelte": "Svelte", ".php": "PHP", ".cs": "C#", ".ipynb": "Notebook", ".tex": "LaTeX"}
# shortcut: hand-kept lists of publicly known names; anything else is only counted. Extend them by hand.
PUBLIC_SKILLS = set("""frontend-design pdf docx xlsx pptx skill-creator mcp-builder webapp-testing canvas-design
algorithmic-art brand-guidelines internal-comms slack-gif-creator theme-factory web-artifacts-builder doc-coauthoring
claude-api simplify code-review security-review loop schedule update-config keybindings-help init review""".split())
PUBLIC_MCP = {"notion": "Notion", "github": "GitHub", "gitlab": "GitLab", "linear": "Linear", "slack": "Slack",
              "figma": "Figma", "chrome-devtools": "Chrome DevTools", "playwright": "Playwright",
              "puppeteer": "Puppeteer", "sentry": "Sentry", "context7": "Context7", "atlassian": "Atlassian",
              "jira": "Jira", "confluence": "Confluence", "gmail": "Gmail", "google-drive": "Google Drive",
              "google-calendar": "Google Calendar", "asana": "Asana", "stripe": "Stripe", "supabase": "Supabase",
              "vercel": "Vercel", "cloudflare": "Cloudflare", "hubspot": "HubSpot", "canva": "Canva",
              "zapier": "Zapier", "airtable": "Airtable", "intercom": "Intercom", "postgres": "Postgres",
              "sqlite": "SQLite", "firecrawl": "Firecrawl", "brave-search": "Brave Search",
              "perplexity": "Perplexity", "claude-in-chrome": "Claude in Chrome",
              "sequential-thinking": "Sequential Thinking", "filesystem": "Filesystem"}
WORDS_PER_TOKEN = 0.75
NOVEL_WORDS = 587_287  # War and Peace


# ---------------------------------------------------------------------------------------------
# Prompt detection, project names, line counts and active time below are adapted from
# claude-wrapped by Zach Nguyen (https://github.com/cszach/claude-wrapped), MIT licence:
#
# MIT License
#
# Copyright (c) 2026 Zach Nguyen
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
# ---------------------------------------------------------------------------------------------

IDLE_GAP_SEC = 300  # longer gaps between messages don't count as active time

# Slash commands that drive the app and ask Claude for nothing.
BUILTIN_COMMANDS = frozenset("""add-dir agents clear compact config context cost doctor effort exit export fast help
hooks ide login logout mcp memory model permissions plugin quit rename resume status statusline terminal-setup theme
usage vim""".split())


PUBLIC_SLASH = BUILTIN_COMMANDS | set("btw copy rewind keybindings plugins voice init review security-review bug feedback release-notes upgrade "
                                     "todos output-style new".split())  # shortcut: hand-kept, see PUBLIC_SKILLS


def is_builtin_command(text):
    m = re.match(r"/([\w:-]+)", text.strip())
    return m is not None and m.group(1) in BUILTIN_COMMANDS


def get_prompt_text(message):
    """The text a person typed, or None for tool results and rows the app added."""
    content = message.get("content")
    if isinstance(content, str):
        text = content
    else:
        blocks = [b for b in content or [] if isinstance(b, dict)]
        if any(b.get("type") == "tool_result" for b in blocks):
            return None
        text = "\n".join(b.get("text") or "" for b in blocks if b.get("type") == "text")
    text = text.strip()
    if not text or text.startswith(("[Request interrupted", "Caveat:")):
        return None
    if text.startswith("<"):
        m = re.search(r"<command-name>\s*(/[\w:-]+)", text[:400])
        if m is None or is_builtin_command(m.group(1)):
            return None
    return text


def get_project_name(directory):
    """The project a working directory belongs to, or None."""
    if not isinstance(directory, str) or not directory or "scratch-workspaces" in directory:
        return None
    m = re.search(r"[/\\]\.claude-worktrees[/\\]([^/\\]+)", directory)
    if m:
        return m.group(1)
    root = re.split(r"[/\\]\.(?:claude[/\\])?worktrees[/\\]", directory)[0].rstrip("/\\")
    if re.fullmatch(r"(?:[A-Za-z]:)?", root) or os.path.normcase(root) == os.path.normcase(str(Path.home())):
        return None
    return re.split(r"[/\\]", root)[-1] or None


def count_changed_lines(edit):
    old = Counter(str(edit.get("old_string") or "").splitlines())
    new = Counter(str(edit.get("new_string") or "").splitlines())
    return sum((new - old).values()), sum((old - new).values())


def count_edit_lines(tool, inp):
    """Lines added and removed by one tool call."""
    if not isinstance(inp, dict):
        return 0, 0
    if tool == "Write":
        return len(str(inp.get("content") or "").splitlines()), 0
    if tool == "NotebookEdit":
        return len(str(inp.get("new_source") or "").splitlines()), 0
    if tool == "Edit":
        return count_changed_lines(inp)
    if tool == "MultiEdit":
        pairs = [count_changed_lines(e) for e in inp.get("edits") or [] if isinstance(e, dict)]
        return sum(a for a, _ in pairs), sum(r for _, r in pairs)
    return 0, 0


def active_seconds(times):
    """Seconds of activity, where gaps over IDLE_GAP_SEC are idle."""
    total, prev = 0.0, None
    for t in sorted(times):
        if prev is not None and t - prev < IDLE_GAP_SEC:
            total += t - prev
        prev = t
    return total

# ---------------------------------------------------------------------- end of adapted code


def epoch(ts):
    """ISO text or epoch number (s or ms) to seconds, or None."""
    try:
        if isinstance(ts, str):
            return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        if isinstance(ts, (int, float)):
            return ts / 1000 if ts > 1e11 else float(ts)
    except (ValueError, OverflowError):
        pass
    return None


local = datetime.fromtimestamp  # all days and hours are in this computer's time zone
md = lambda d: f"{d:%b} {d.day}"          # "Sep 2"
mdl = lambda d: f"{d:%B} {d.day}"         # "September 2"
hour12 = lambda h: "Midnight" if h == 0 else "Noon" if h == 12 else f"{h % 12} {'AM' if h < 12 else 'PM'}"
clock = lambda dt: f"{dt.hour % 12 or 12}:{dt:%M} {'AM' if dt.hour < 12 else 'PM'}"


def duration(sec):
    h, m, s = int(sec // 3600), int(sec % 3600 // 60), int(sec % 60)
    return f"{h}h {m}m" if h else f"{m}m {s}s" if m else f"{s}s"


def short(x):
    """Billions or millions, rounded for display."""
    return round(x) if x >= 10 else round(x, 1) if x >= 1 else round(x, 3)


def model_name(m):
    """claude-opus-4-5-20251101 -> Opus 4.5; models that aren't Claude's -> Other."""
    if not m.startswith("claude"):
        return "Other"
    parts = [p for p in m.split("-") if p != "claude" and not (p.isdigit() and len(p) == 8)]
    words = " ".join(p.capitalize() for p in parts if not p.isdigit())
    nums = ".".join(p for p in parts if p.isdigit())
    return f"{words} {nums}".strip() or m


def artist_name(server):
    """MCP server name as shown: claude_ai_Notion -> Notion, plugin_<plugin>_<server> -> <plugin>."""
    if server.startswith("claude_ai_"):
        server = server[len("claude_ai_"):]
    elif server.startswith("plugin_"):
        server = server[len("plugin_"):].split("_", 1)[0]
    return server.replace("_", " ")


def public_mcp(server):
    """The public name of an MCP server or plugin (claude_ai_Notion -> Notion), or None if it isn't known."""
    s = re.sub(r"[^a-z0-9]+", "-", server.lower())
    return next((label for key, label in PUBLIC_MCP.items() if re.search(rf"(^|-){re.escape(key)}(-|$)", s)), None)


def public_slash(cmd):
    name = cmd[1:].split(":")[-1]
    return "/" + name if cmd[1:] in PUBLIC_SLASH or name in PUBLIC_SKILLS else None


def share_safe(counter, public):
    """(top 5 rows, how many distinct, total uses): public names shown, the rest grouped as private ones."""
    shown, private = Counter(), Counter()
    for name, n in counter.items():
        label = public(name)
        if label:
            shown[label] += n
        else:
            private[name] += n
    if private:
        shown[f"{len(private)} private one{'s' if len(private) > 1 else ''}"] = sum(private.values())
    return top(shown, 5), len(shown) - bool(private) + len(private), sum(counter.values())


def mask(word):
    return MASK.get(word, word)


def top(counter, n):
    return [[k, v] for k, v in counter.most_common(n)]


# ------------------------------------------------------------------------------- reading

def load_history(root, year):
    """Typed prompts: rows of this year, every session id typed in, when ids start, and typed text -> times."""
    rows, ids, ids_since, typed_at = [], set(), None, defaultdict(list)
    try:
        f = open(root / "history.jsonl", encoding="utf-8", errors="replace")
    except OSError:
        return rows, ids, ids_since, typed_at
    with f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = epoch(r.get("timestamp")) if isinstance(r, dict) else None
            if t is None:
                continue
            sid = r.get("sessionId")
            if sid:
                ids.add(sid)
                ids_since = t if ids_since is None else min(ids_since, t)
            dt = local(t)
            text = r.get("display")
            if isinstance(text, str) and text.strip():
                typed_at[text.strip()[:40]].append(t)
                if dt.year == year:
                    rows.append((dt, text.strip(), r.get("project"), sid))
    return rows, ids, ids_since, typed_at


def new_bucket():
    return {"tok": 0, "out": 0, "cache": 0, "hour": [0] * 24, "tools": Counter(), "models": Counter(),
            "days": set()}


def scan(root, year, typed_ids, ids_since, typed_at):
    """One pass over every session log."""
    y0, y1 = datetime(year, 1, 1).timestamp(), datetime(year + 1, 1, 1).timestamp()
    T = {"you": new_bucket(), "sub": new_bucket(), "script": new_bucket()}
    seen_msg, seen_tool, seen_prompt = set(), set(), set()
    you_prompts = defaultdict(list)  # date -> [(datetime, project)]
    you_sessions, scripted = set(), 0
    exts, mcp, skills, skill_names = Counter(), Counter(), Counter(), set()
    runs, prs = [], {}
    lines = [0, 0]
    longest = (0.0, None)
    TS = re.compile(r'"timestamp":"([^"]+)"')
    paths = (root / "projects").rglob("*.jsonl") if (root / "projects").is_dir() else []
    # Main logs first: forked sub-agents copy the parent's replies, which belong to the parent.
    paths = sorted(paths, key=lambda p: ("subagents" in p.parts or p.name.startswith("agent-"), str(p)))

    for path in paths:
        sub_file = "subagents" in path.parts or path.name.startswith("agent-")
        ep, first, last, times = None, None, None, []
        F = new_bucket()                 # this file's numbers, filed under you/script at the end
        msgs = {}                        # message id -> (row, usage); the fullest copy of a streamed reply
        tools_here = []                  # (name, input, epoch, sidechain)
        prompts, said = [], []           # said: (text start, time) of every prompt, to match typed history
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if sub_file:  # every row counts for when a sub-agent ran
                    m = TS.search(line)
                    if m:
                        t = epoch(m.group(1))
                        if t is not None:
                            first = t if first is None else first
                            last = t
                is_user, is_asst = '"type":"user"' in line, '"type":"assistant"' in line
                if not (is_user or is_asst or '"pr-link"' in line or (ep is None and '"entrypoint"' in line)):
                    continue
                # Tool results are most of the bytes and are never prompts: take only their time.
                if is_user and not is_asst and '"type":"tool_result"' in line:
                    m = TS.search(line)
                    t = m and epoch(m.group(1))
                    if t and not sub_file and '"isSidechain":true' not in line:
                        times.append(t)
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(r, dict):
                    continue
                ep = ep or r.get("entrypoint")
                t = epoch(r.get("timestamp"))
                if t is None:
                    continue
                kind, msg = r.get("type"), r.get("message")
                if kind == "pr-link" and isinstance(r.get("prUrl"), str):
                    prs[r["prUrl"]] = min(prs.get(r["prUrl"], t), t)
                    continue
                if kind not in ("user", "assistant") or not isinstance(msg, dict):
                    continue
                side = bool(r.get("isSidechain")) or sub_file
                if not side:
                    times.append(t)
                    first = t if first is None else min(first, t)
                if not (y0 <= t < y1):
                    continue
                if kind == "user":
                    if side or r.get("isMeta") or r.get("isCompactSummary"):
                        continue
                    text = get_prompt_text(msg)
                    if text is None:
                        continue
                    said.append((text[:40], t))
                    uid = r.get("uuid") or f"{path.stem}:{t}"
                    if uid not in seen_prompt:
                        seen_prompt.add(uid)
                        prompts.append((local(t), r.get("cwd")))
                    continue
                u, mid = msg.get("usage"), msg.get("id") or r.get("uuid")
                if isinstance(u, dict) and msg.get("model") not in (None, "<synthetic>") and mid:
                    old = msgs.get(mid)
                    if old is None or (u.get("output_tokens") or 0) >= (old[3].get("output_tokens") or 0):
                        msgs[mid] = (t, msg.get("model"), side, u)
                for c in msg.get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("id") not in seen_tool:
                        seen_tool.add(c.get("id"))
                        tools_here.append((str(c.get("name") or "?"), c.get("input"), side))

        # Who ran this session?
        if sub_file:
            who = "sub"
        elif str(ep).startswith("sdk"):
            who = "script"
        elif ep in (None, "cli") and ids_since is not None and (first is None or first >= ids_since) \
                and path.stem not in typed_ids \
                and not any(abs(t - x) < 120 for txt, t in said for x in typed_at.get(txt, ())):
            # A cli session with none of its prompts in history.jsonl (by session id, or by the same
            # text within two minutes, for prompts history saved under another id): nobody typed in it.
            who = "script"
        else:
            who = "you"

        for mid, (t, model, side, u) in msgs.items():
            if mid in seen_msg:  # resumed sessions repeat earlier replies
                continue
            seen_msg.add(mid)
            n = sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                             "cache_creation_input_tokens"))
            b = T["sub"] if side else F
            b["tok"] += n
            b["out"] += u.get("output_tokens") or 0
            b["cache"] += u.get("cache_read_input_tokens") or 0
            dt = local(t)
            b["hour"][dt.hour] += n
            b["models"][model] += n
            b["days"].add(dt.date())
        for name, inp, side in tools_here:
            (T["sub"] if side else F)["tools"][name] += 1
            a, d = count_edit_lines(name, inp)
            lines[0] += a
            lines[1] += d
            if name == "Skill" and isinstance(inp, dict):
                sk = str(inp.get("skill") or inp.get("command") or "?")
                skill_names.add(sk)
                if who == "you" and not side:
                    skills[sk.split(":")[-1]] += 1
            if who != "you" or side:
                continue
            if name.startswith("mcp__"):
                mcp[name.split("__")[1]] += 1
            if name in ("Edit", "Write", "MultiEdit") and isinstance(inp, dict) and isinstance(inp.get("file_path"), str):
                exts[Path(inp["file_path"]).suffix.lower()] += 1

        B = T[who]
        for k in ("tok", "out", "cache"):
            B[k] += F[k]
        B["hour"] = [a + b for a, b in zip(B["hour"], F["hour"])]
        B["tools"].update(F["tools"])
        B["models"].update(F["models"])
        B["days"] |= F["days"]
        if who == "you" and prompts:
            you_sessions.add(path.stem)
            for dt, cwd in prompts:
                you_prompts[dt.date()].append((dt, get_project_name(cwd)))
        if who == "script" and (F["tok"] or F["tools"]):
            scripted += 1
        if sub_file and first is not None and y0 <= first < y1:
            runs.append((first, last))
        if not sub_file:
            act = active_seconds([x for x in times if y0 <= x < y1])
            if act > longest[0]:
                longest = (act, local(max(first or y0, y0)).date())

    return {"T": T, "you_prompts": you_prompts, "you_sessions": you_sessions, "scripted": scripted,
            "exts": exts, "mcp": mcp, "skills": skills, "skill_names": skill_names, "runs": runs,
            "prs": sum(1 for t in prs.values() if y0 <= t < y1), "lines": lines, "longest": longest,
            "files": len(paths)}


def most_at_once(runs):
    """(count, when) of the most overlapping runs, and the same for 00:00-05:59 local time."""
    ev = sorted([(s, 1) for s, e in runs] + [(e, -1) for s, e in runs])  # ends sort before starts
    best, night, n = (0, None), (0, None), 0
    for t, d in ev:
        n += d
        if d == 1 and n > best[0]:
            best = (n, t)
        if d == 1 and n > night[0] and local(t).hour < 6:
            night = (n, t)
    return best, night


def known_skills(root, used):
    """Names a typed slash command must match to count as a skill."""
    names = set(used)
    for d in (root / "skills", root / "commands"):
        if d.is_dir():
            names |= {p.stem for p in d.iterdir()}
    if (root / "plugins").is_dir():
        names |= {p.parent.name for p in (root / "plugins").rglob("SKILL.md")}
    return names | {n.split(":")[-1] for n in names}


# ------------------------------------------------------------------------------ the data

def compute(root, year, name="You", today=None):
    today = today or date.today()
    hist, typed_ids, ids_since, typed_at = load_history(root, year)
    S = scan(root, year, typed_ids, ids_since, typed_at)
    T = S["T"]

    # Prompts per day = the bigger of typed history and your own session logs; hours from the winner.
    hist_days = defaultdict(list)
    for dt, text, proj, sid in hist:
        if not is_builtin_command(text):
            hist_days[dt.date()].append((dt, get_project_name(proj), sid))
    days, months, hours, wd, projects = {}, [0] * 12, [0] * 24, [0] * 7, Counter()
    sessions = set(S["you_sessions"])
    latest = None
    for d in set(hist_days) | set(S["you_prompts"]):
        h, s = hist_days.get(d, []), S["you_prompts"].get(d, [])
        pick = h if len(h) >= len(s) else s
        days[d] = len(pick)
        months[d.month - 1] += len(pick)
        wd[d.weekday()] += len(pick)
        for row in pick:
            hours[row[0].hour] += 1
            if row[1]:
                projects[row[1]] += 1
            if row[0].hour < 6 and (latest is None or row[0].time() > latest.time()):
                latest = row[0]
        sessions |= {row[2] for row in h if row[2]}
    total, active = sum(days.values()), sorted(days)

    runs_ = []  # longest streak
    for d in active:
        if d - timedelta(1) not in days:
            e = d
            while e + timedelta(1) in days:
                e += timedelta(1)
            runs_.append(((e - d).days + 1, d))
    streak, streak_from = max(runs_, key=lambda r: r[0]) if runs_ else (0, date(year, 1, 1))
    best = max(active, key=lambda d: days[d]) if active else None
    doy = lambda d: (d - date(year, 1, 1)).days

    # Typed text: counts only.
    typed = [text for dt, text, proj, sid in hist if not text.startswith("/")]
    slash = Counter(text.split()[0] for dt, text, proj, sid in hist if SLASH_CMD.match(text.split()[0]))
    swears, lengths = Counter(), []
    please = thanks = questions = 0
    for text in typed:
        clean = PLACEHOLDER.sub(" ", text)
        lengths.append(len(clean.split()))
        low = clean.lower()
        for w in re.findall(r"[a-z']+", low):
            if w in SWEARS:
                swears[mask(w)] += 1
        please += low.count("please")
        thanks += len(re.findall(r"\bthank", low))
        questions += "?" in clean

    # Skills: the Skill tool in your sessions, plus typed /commands that name a skill.
    skills = Counter(S["skills"])
    known = known_skills(root, S["skill_names"])
    for cmd, n in slash.items():
        c = cmd.lstrip("/")
        if not is_builtin_command(cmd) and (c in known or c.split(":")[-1] in known):
            skills[c.split(":")[-1]] += n

    genres = Counter()
    for ext, n in S["exts"].items():
        if ext:
            genres[EXT.get(ext, "Other")] += n  # an unknown extension could name something private
    artists = Counter()
    for server, n in S["mcp"].items():
        artists[artist_name(server).lower()] += n
    skill_rows, skills_used, skill_calls = share_safe(skills, lambda k: k if k in PUBLIC_SKILLS else None)
    artist_rows, artists_used, artist_calls = share_safe(artists, public_mcp)
    slash_rows, slash_used, slash_calls = share_safe(slash, public_slash)

    you, sub, scr = T["you"], T["sub"], T["script"]
    crew_tok = sub["tok"] + scr["tok"]
    by_model = Counter()
    for m, n in you["models"].items():
        by_model[model_name(m)] += n
    models = [[m, round(n / you["tok"] * 100)] for m, n in by_model.most_common(5)] if you["tok"] else []
    rest = you["tok"] - sum(n for _, n in by_model.most_common(5))
    if you["tok"] and rest > 0:
        models.append(["Everything else", round(rest / you["tok"] * 100)])
    you_calls = sum(you["tools"].values())

    runs = S["runs"]
    (at_once, at_when), (night_n, night_when) = most_at_once(runs)
    starts = Counter(local(s).date() for s, e in runs)
    busy = max(starts, key=starts.get) if starts else None
    ag_hour = [0] * 24
    for s, e in runs:
        ag_hour[local(s).hour] += 1
    tok_days = sorted(you["days"] | sub["days"] | scr["days"])
    out_all = you["out"] + sub["out"] + scr["out"]
    longest_sec, longest_day = S["longest"]

    return {
        "name": name, "year": year, "asOf": today.isoformat(),
        "prompts": total, "sessions": len(sessions), "days": len(active),
        "perDay": round(total / len(active)) if active else 0, "since": mdl(active[0]) if active else "",
        "agentTok": short(crew_tok / 1e9), "subTok": short(sub["tok"] / 1e9), "scriptTok": short(scr["tok"] / 1e9),
        "youTools": you_calls, "agentTools": sum(sub["tools"].values()) + sum(scr["tools"].values()),
        "scripted": S["scripted"],
        "months": months, "hours": hours,
        "streak": streak, "streakFrom": doy(streak_from),
        "best": [md(best), days[best]] if best else ["", 0],
        "weekend": round((wd[5] + wd[6]) / total * 100) if total else 0,
        "day": {str(doy(d)): days[d] for d in active},
        "tokens": short(you["tok"] / 1e9), "cache": round(you["cache"] / you["tok"] * 100) if you["tok"] else 0,
        "written": short(you["out"] / 1e6), "novels": round(you["out"] * WORDS_PER_TOKEN / NOVEL_WORDS),
        "tokHour": [round(x / 1e9, 3) for x in you["hour"]],
        "agTokHour": [round((a + b) / 1e9, 3) for a, b in zip(sub["hour"], scr["hour"])],
        "models": models,
        "agents": len(runs), "atOnce": at_once,
        "atOnceWhen": f"{local(at_when):%A %b} {local(at_when).day}, {clock(local(at_when))}" if at_when else "",
        "agentBusy": [md(busy), starts[busy]] if busy else ["", 0],
        "agentRun": duration(statistics.median(e - s for s, e in runs)) if runs else "",
        "agHour": ag_hour,
        "genres": top(genres, 5), "slash": slash_rows, "slashUsed": slash_used, "slashCalls": slash_calls,
        "skills": skill_rows, "skillsUsed": skills_used, "skillCalls": skill_calls,
        "artists": artist_rows, "artistsUsed": artists_used, "artistCalls": artist_calls,
        "swears": top(swears, 5), "swearTotal": sum(swears.values()), "typed": len(typed),
        "please": please, "thanks": thanks,
        "questions": round(questions / len(typed) * 100) if typed else 0,
        "medianWords": int(statistics.median(lengths)) if lengths else 0,
        "projects": [n for _, n in projects.most_common(5)], "projectCount": len(projects),  # counts, no names
        "bash": round(you["tools"]["Bash"] / you_calls * 100) if you_calls else 0,
        "lines": S["lines"][0], "removed": S["lines"][1], "prs": S["prs"],
        "longest": [duration(longest_sec), md(longest_day)] if longest_day else ["", ""],
        "latest": [clock(latest), md(latest)] if latest else ["", ""],
        "nightShift": [hour12(local(night_when).hour), night_n] if night_when else ["", 0],
        "tokWindow": f"{mdl(tok_days[0])} to {mdl(tok_days[-1])}" if tok_days else "",
        "wordsTyped": sum(lengths),
        "claudeWords": round(out_all * WORDS_PER_TOKEN),
        "_files": S["files"],
    }


# ------------------------------------------------------------------------------ the page

def write_page(data, year):
    html = TEMPLATE.read_text(encoding="utf-8")
    if not DATA_BLOCK.search(html):
        sys.exit(f"{TEMPLATE} has no wrapped-data block")
    # "<" as < keeps the JSON valid and stops any name or word from closing the script tag.
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c") if data else ""
    html = DATA_BLOCK.sub(lambda m: m.group(1) + blob + m.group(3), html, count=1)
    out = Path.home() / f"claude-wrapped-{year}.html"
    out.write_text(html, encoding="utf-8")
    return out


def first_name():
    try:
        n = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        n = []
    return n[0] if n else "You"


# ------------------------------------------------------------------------------ self-test

def self_test():
    """Tiny made-up logs, checked against hand-counted answers."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        proj = root / "projects" / "-home-ada-moonbase"
        (proj / "s1" / "subagents").mkdir(parents=True)
        ts = lambda d, hm: datetime(2026, 6 if d < 10 else 5, d, *hm).astimezone().isoformat()
        ms = lambda d, hm: int(datetime(2026, 6, d, *hm).timestamp() * 1000)

        def write(p, rows):
            p.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))  # compact, like real logs

        def user(d, hm, text, uid, **kw):
            return dict({"type": "user", "timestamp": ts(d, hm), "uuid": uid, "cwd": "/home/ada/moonbase",
                         "message": {"role": "user", "content": text}}, **kw)

        def reply(d, hm, mid, out, *tools, **kw):
            content = [{"type": "tool_use", "id": t[0], "name": t[1], "input": t[2]} for t in tools]
            return dict({"type": "assistant", "timestamp": ts(d, hm), "message": {
                "id": mid, "model": "claude-opus-4-5-20251101", "content": content,
                "usage": {"input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 100,
                          "cache_creation_input_tokens": 5}}}, **kw)

        # Typed history: June 1, 2, 3 (a 3-day streak), June 5, and a history row with no session id
        # that is older than every session log, so old untagged sessions still count as you.
        hist = [{"display": t, "timestamp": ms(d, (10, 0)), "project": "/home/ada/moonbase", "sessionId": "s1"}
                for d, t in ((1, "fix the zanzibar tests please"),
                             (2, "why is this damn thing failing? [Pasted text #1 +40 lines]"),
                             (3, "/rename moon"), (3, "/deploy-moonbase now"), (3, "/home/ada/secret-plan.md see"),
                             (3, "ship it"), (5, "one more time"))]
        hist.insert(0, {"display": "hello", "timestamp": ms(1, (8, 0)), "project": "/home/ada/moonbase"})
        hist.append({"display": "add a moon", "timestamp": ms(8, (9, 59)), "project": "/home/ada/moonbase",
                     "sessionId": "other"})
        write(root / "history.jsonl", hist)

        # s1: your session. Reply m1 streams in twice (count the fuller one once) and calls Bash.
        write(proj / "s1.jsonl", [
            {"type": "mode", "sessionId": "s1"},
            user(1, (10, 0), "fix the zanzibar tests please", "u1", entrypoint="cli"),
            reply(1, (10, 1), "m1", 3, entrypoint="cli"),
            reply(1, (10, 1), "m1", 20, ("t1", "Bash", {"command": "ls"}), entrypoint="cli"),
            user(1, (10, 2), [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}], "u2"),
            reply(1, (10, 3), "m4", 1, ("t2", "Write", {"file_path": "/x/a.py", "content": "a\nb\n"}), entrypoint="cli"),
        ])
        # s2: a cli session nobody typed in (not in history) -> crew. It also repeats m1 (a resume copy).
        write(proj / "s2.jsonl", [
            user(2, (9, 0), "You are a worker. Do the thing.", "u3", entrypoint="cli"),
            reply(1, (10, 1), "m1", 20, entrypoint="cli"),
            reply(2, (9, 1), "m2", 7, entrypoint="cli"),
        ])
        # s3: scripted (claude -p).
        write(proj / "s3.jsonl", [reply(2, (11, 0), "m3", 2, entrypoint="sdk-cli")])
        # s4: a May session from before history.jsonl had session ids: not in history, still you.
        # It also uses a private skill and MCP server (counted, never named) and two public ones (named).
        write(proj / "s4.jsonl", [user(20, (9, 0), "hi", "u4"), reply(
            20, (9, 1), "m5", 4, ("t3", "Skill", {"skill": "secret-sauce"}), ("t4", "Skill", {"skill": "pdf"}),
            ("t5", "mcp__acme-vault__get", {}), ("t6", "mcp__claude_ai_Notion__search", {}))])
        # Sub-agents: a 10:00-10:30, b 10:10-10:20, c starts as a ends -> at most 2 at once, at 10:10.
        for n, (a, b, mid) in {"a": ((10, 0), (10, 30), "ma"), "b": ((10, 10), (10, 20), "mb"),
                               "c": ((10, 30), (10, 40), "mc")}.items():
            fork = [reply(1, (10, 1), "m1", 20, isSidechain=True)] if n == "a" else []  # a forked copy of m1
            write(proj / "s1" / "subagents" / f"agent-{n}.jsonl", fork + [
                user(1, a, "go", "su" + n, isSidechain=True), reply(1, b, mid, 1, isSidechain=True)])
        # s5: history saved its prompt under another session id; same text, seconds apart -> still you.
        write(proj / "s5.jsonl", [user(8, (10, 0), "add a moon", "u5", entrypoint="cli"),
                                  reply(8, (10, 1), "m6", 5, entrypoint="cli")])

        D = compute(root, 2026, "Ada", today=date(2026, 6, 6))
        T = scan(root, 2026, *load_history(root, 2026)[1:])["T"]
        tok = lambda out: 10 + out + 100 + 5
        assert T["you"]["tok"] == tok(20) + tok(1) + tok(4) + tok(5), T["you"]["tok"]  # m1 once (fuller copy), m4-m6
        assert T["script"]["tok"] == tok(7) + tok(2), T["script"]["tok"]         # m2, m3; s2's copy of m1 not again
        assert T["sub"]["tok"] == 3 * tok(1), T["sub"]["tok"]                    # ma, mb, mc
        assert D["streak"] == 3 and D["streakFrom"] == (date(2026, 6, 1) - date(2026, 1, 1)).days, D["streak"]
        assert D["days"] == 6 and D["prompts"] == 9, (D["days"], D["prompts"])  # s4 adds May 20, s5 June 8
        assert D["atOnce"] == 2 and "10:10 AM" in D["atOnceWhen"], (D["atOnce"], D["atOnceWhen"])
        assert D["agents"] == 3, D["agents"]
        assert D["scripted"] == 2 and D["youTools"] == 6 and D["bash"] == 17, (D["scripted"], D["youTools"])
        assert D["genres"] == [["Python", 1]] and D["lines"] == 2, (D["genres"], D["lines"])
        assert D["swears"] == [["d*mn", 1]] and D["please"] == 1, D["swears"]
        assert D["wordsTyped"] == 5 + 1 + 6 + 2 + 3 + 3, D["wordsTyped"]        # placeholder not counted
        assert D["claudeWords"] == round((20 + 1 + 4 + 5 + 7 + 2 + 3) * 0.75), D["claudeWords"]
        assert sorted(D["slash"]) == [["/rename", 1], ["1 private one", 1]], D["slash"]  # the path is a prompt
        assert D["sessions"] == 4, D["sessions"]  # s1, s4, s5, other
        # Share-safe: public names shown, private ones only counted, no project names, prompt words or paths.
        assert sorted(D["skills"]) == [["1 private one", 1], ["pdf", 1]] and D["skillsUsed"] == 2, D["skills"]
        assert sorted(D["artists"]) == [["1 private one", 1], ["Notion", 1]] and D["artistsUsed"] == 2, D["artists"]
        assert D["projects"] == [9] and D["projectCount"] == 1, (D["projects"], D["projectCount"])
        out = json.dumps(D).lower()
        for secret in ("moonbase", "zanzibar", "secret-sauce", "acme", "deploy", "secret-plan", "/home", "/x/"):
            assert secret not in out, secret
    block = DATA_BLOCK.search(TEMPLATE.read_text(encoding="utf-8"))
    assert block and not block.group(2).strip(), "the shipped page must have an empty data block"
    print("self-test passed")


# ------------------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description="Your year with Claude Code, as a Wrapped page. Runs locally.")
    ap.add_argument("--json", action="store_true", help="print the data only")
    ap.add_argument("--demo", action="store_true", help="open the page with a made-up person")
    ap.add_argument("--name", help="name on the page (default: first name from git config, else You)")
    ap.add_argument("--year", type=int, default=date.today().year)
    ap.add_argument("--self-test", action="store_true", help="check the counting rules and exit")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    data = {}
    if not a.demo:
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        if not root.is_dir():
            sys.exit(f"No Claude Code data at {root}. Try --demo.")
        t0 = time.time()
        print(f"Reading {root} (nothing leaves this computer)...", file=sys.stderr)
        data = compute(root, a.year, a.name or first_name())
        print(f"Read {data.pop('_files')} session logs in {time.time() - t0:.1f} s.", file=sys.stderr)
    if a.json:
        print(json.dumps(data, indent=1, ensure_ascii=False))
        return
    out = write_page(data, a.year)
    print(f"Wrote {out}", file=sys.stderr)
    webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
