---
name: reddit-research
description: Serious-research procedure. Check what past sessions and the vault already know (wrecall, raw transcripts), research multi-source, read Reddit through the owner's logged-in browser at a human pace, and bank distilled findings (wnote). Use before a novel task, when a named project has no context here, or when a question is about practitioner experience — what settings people actually use, what broke for them, which tool won — rather than documentation.
---
# Research

## Before and after any search

1. **Look first.** `wrecall --brief "<topic>"` (no LLM, ~25 ms), then full `wrecall` only if it shows something. Answers are leads to verify. If the vault is silent, search the raw Claude Code transcripts across every project: `python3 <this skill>/scripts/session-recall --help`. If it is covered, start from the banked conclusions and do not re-research.
2. **On a miss, use several sources.** GitHub for reference implementations, official docs for behaviour, Reddit (below) for what people found out. Prefer primary sources. Keep conclusions, not dumps. Where the `api-anything` CLI is installed, it reads Hacker News, GitHub, arXiv, YouTube, Mastodon and about a hundred other public sites as JSON over plain HTTP (`api-anything sites`, `api-anything ops <site>`, `api-anything call hacker-news search query=… --fields title,url --max-tier 1`). Label that layer by its source; it does not reach Reddit (`blocked`), so it never stands in for the Reddit layer below.
3. **Bank what you established.** `wnote <slug> "body"` upserts what is true now; `wnote <slug> --section 기록 --append "- <date> — …"` adds a dated line; long bodies go on stdin. Record the question, the load-bearing findings, the top sources, what you built from them, and label research notes `research`. Sources drift, so date-stamp.

Never call `wrecall` or `wnote` by their `~/dev/weft/...` path; only the owner host has it. Skip this loop for trivial or known tasks.

## Reddit

Reddit holds a class of knowledge that documentation does not: what people who
actually ran the thing found out. Settings they measured, the workflow that was
quietly broken, the correction in the comments that the author conceded.

**This machine cannot reach Reddit any other way.** Measured 2026-08-22:

| Route | Result |
|---|---|
| `www.reddit.com/….json`, generic UA | **403** |
| `www.reddit.com/….json`, descriptive UA | **403** |
| `old.reddit.com` | **403** |
| `r.jina.ai` text proxy | **403** |
| `https://www.reddit.com/api/v1/access_token` | **401 — reachable** |
| The owner's armed Firefox tab | **works** |

So there are exactly two viable paths, and one of them needs credentials that do
not exist yet. Do not waste a round discovering this again.

## Automatic setup and visible access

All browser access goes through Browser Tunnel and its extension; do not replace
it with another browser-control channel. Open and arm only task-owned research
tabs. Browser Tunnel 0.3.5 displays an on-page “Active on this tab” notice with the
host, tab ID and current action, plus a stop-access button. The toolbar badge and
popup identify armed tabs on pages where Firefox prohibits an overlay.

The browser notice is the primary notification; do not request per-use approval
or require a CLI announcement for every tunnel command. Give a concise CLI status
if the browser cannot show the notice, setup fails, or the task will take a while.
Persistent research access survives Firefox restarts. Honor explicit revocation
or a disabled tunnel; do not silently turn either back on. If setup is unavailable,
report the actual missing component rather than repeatedly asking to arm a tab.
Never post, vote, comment, or control unrelated tabs under this research permission.

## Which path to use

**1. Browser Tunnel (works today, no Reddit API setup).** Read through `firefox-control`.
Handles logged-in-only content and anything Reddit gates. Costs: HTML parsing,
lazy-loaded comments, and Reddit's CSP blocks `eval` — use `snapshot` and parse
the DOM, never `eval`. An already armed tab can carry the first `open`, or the
owner-authorized persistent “Allow automatic research tabs” setting lets
the sweep bootstrap and arm its own disposable tabs. Inside tabs it created,
the skill may run searches, navigate results, inspect rendered post bodies and
comments, and follow relevant comment continuation links without another click.

**2. The OAuth API (better, needs a one-time app).** The token endpoint answers,
so a script-type app at reddit.com/prefs/apps plus `REDDIT_CLIENT_ID` /
`REDDIT_CLIENT_SECRET` registered through `secret-registration` would give complete comment trees as JSON
with no scraping. **Anonymous MCP servers will not work here** — they hit the
same 403 endpoints. Only credentialed ones can.

## Arrive from Google, not Reddit's search

Reddit's own search is poor and rate-limits hard. Google indexes the threads
properly, and arriving from a search engine is what a person does:

    https://www.google.com/search?q=<terms>+site:reddit.com

Then pull the `reddit.com/r/*/comments/*` permalinks out of the results page and
visit them.

When the question depends on matching language inside comments rather than post
topics, use Reddit's rendered comment-search view from an agent-created tab as a
second discovery angle. Open promising results as separate armed tabs and read
their surrounding thread context; a search-result excerpt alone is not evidence.

## Pace it

Never fire pages back to back. Identical intervals from one session are the
pattern that gets a browser challenged, and being challenged costs the owner
their session, not just the run.

    9–14 s   after a navigate, before the snapshot
    16–30 s  between threads
    20–40 s  between search queries

`scripts/sweep` implements this. It takes queries, does the Google hop, visits
up to two threads per query, and saves each page. Expect a five-query sweep to
take **fifteen to twenty-five minutes**. Say so up front, then do other work
while it runs — the gaps are working time, not waiting.

The sweep talks to the tunnel through the sibling `firefox-control` wrapper, which
runs `tunnel_cmd.py` inside the `browser` wsecret scope. Set `TUNNEL_CMD` only to
point it somewhere else. If it exits at once with "could not open a research tab",
run `firefox-control open https://www.google.com/` by hand: a `401 unauthorized`
means the command is running outside the scope, not that no tab is armed.

Two things seen in practice (2026-09-03): `firefox-control tabs` can print
"unrouted: no extension has registered named tabs" while `armed` and `open` work,
so trust `armed`. And a Google page containing `sorry/index` links is a challenge —
stop searching from that tab and close it, even if the page still rendered.

## Open your own tabs

Browser Tunnel 0.3.1 added `open`, which creates a NEW tab and arms it:

    scripts/firefox-control open 'https://www.reddit.com/r/x/comments/y/'
    scripts/firefox-control --tab reddit-1 snapshot --save DIR
    scripts/firefox-control close --tab 267        # by ID, not name

**Close by tab id, never by name.** Names are derived from the host and are
disambiguated only while they collide: close `reddit-1` and the remaining
`reddit-2` immediately renames itself to `reddit`, so a script that closes by
name gets one tab and then fails on the next. `open` returns the tab id in its
result — keep it and use it. Names are for a person choosing a tab; ids are for
a script that made one.

The owner authorized automatic research-tab setup on 2026-09-10. Do not ask for
a tab to be armed before each task. Use the persistent research-tab grant, or
an already armed carrier, to open a new tab through the extension.
`~/.hermes/tunnel/enabled` must still be set. The research grant permits opening an HTTPS
tab only; subsequent actions require that new tab to be armed. Prefer `open`
over `navigate` so the owner's own tab is never taken away from them.

Close what you opened.

## Reading a thread

Post body and comments live in predictable containers:

    post:     <div id="t3_…-post-rtjson-content">
    comments: <div id="…-comment-rtjson-content">

Strip tags, dedupe, and drop anything under ~60 characters — that filters
Reddit's chrome without losing content.

## Read the surface layer first

One page gives the top-level comments and the first reply of each branch —
measured at **79 of them** on a busy thread, against **38** "More replies" links
leading to separate continuation pages. `?limit=500` does not help: it returned
*fewer* (72) with the same 37 links.

The surface layer is the default because every finding that changed a decision
in the measured runs appeared there. Following all 38 continuations costs about
**fifteen minutes per thread** at a safe pace. Do not expand everything. Search
comments independently when useful, and follow a continuation when a specific
branch is likely to answer the research question. Record why that branch earned
the extra request.

Note for driving the page: Reddit's CSP blocks `eval`, but `click` works —
`executeScript` with a function is injected, not eval'd. It does not help with
"More replies" though, because those are `<a href>` links, not expanders.

## The whole tree in one request (`SWEEP_JSON=1`, on trial since 2026-11-23)

A thread URL with `.json?limit=500&raw_json=1` answers the logged-in browser with
Reddit's own JSON: the post and the nested comment tree, with scores, in the same
single request the rendered page costs. `SWEEP_JSON=1 scripts/sweep …` reads threads
that way and saves `tNN/thread.json`; `scripts/extract DIR/thread.json` prints every
comment with score and depth and says how many stayed behind "more" stubs. Measured
2026-11-23 on four threads of 31 to 45 comments, two by `capture` and two by the
in-page `read` of Browser Tunnel 0.4.6: the whole tree, nothing left unloaded, no
challenge, pauses unchanged. On threads that small the rendered page gave the same
comments (20 and 19 past the 60-character floor either way), so there the gain is
score and depth, not coverage. A busy thread with "More replies" links is where the
tree should win; that is not measured yet.

- With Browser Tunnel 0.4.6 or later the sweep loads the thread's page as usual
  (`page.html`), then asks for the JSON from inside that page:
  `firefox-control --tab ID read reddit-thread path=/r/SUB/comments/ID/SLUG/ --save F`.
  `read` runs a named read from the tunnel's `reads.json` (`firefox-control reads`
  lists them), drops the session's `modhash`, and exits 4 when the answer lost its
  expected shape: the site changed, so use the page. `fetch URL` is the bare form:
  the tab's own origin only, GET only in a research tab.
- With an older extension the sweep navigates to the `.json` URL and takes the body
  with `capture`, because Firefox shows a JSON document in a privileged viewer where
  `snapshot` fails with "Missing host permission for the tab". It strips `modhash`
  itself; do the same in any hand-made capture.
- A thread that gives no JSON keeps or falls back to the rendered page by itself.
- It is opt-in because a `.json` navigation is not what a person's browser does. The
  pacing rules and the governor apply unchanged. Stop at the first challenge.

## What to bring back

**The comments outrank the post.** On the two threads researched this way, every
finding that changed a decision came from the comments:

- an author's own explanation refuted with a source link, which he conceded
- a published workflow still shipping a stray test LoRA the article said was removed
- practitioners' denoise range differing from the article's by half
- "i2i is lacking with z-image, so consistency is not good" — a frank assessment
  of a technique, from someone who used it, that exists in no README

So: read the comments, and rank a specific claim with evidence above a confident
summary.

**Verify what you can, locally.** A Reddit claim about a tool you have installed
is checkable. The "ComfyUI downscales to 1MP with AREA" claim was confirmed by
reading `comfy_extras/nodes_qwen.py` on disk — that turned a rumour into a fact
and found a real defect in the owner's own pipeline. Always prefer this to
repeating the post.

**Separate read from inferred.** If a linked page could not be opened, say so
rather than letting a linked file stand in for it. Both failures happened here.

## Governor

- Never post, vote, or comment. Read only.
- Search, click, type, navigate, and expand only inside tabs the skill created;
  an existing user tab remains a carrier or an explicitly armed target, never
  an autonomous research surface.
- Never send the owner's credentials or session anywhere.
- If a page 403s or challenges, stop the sweep. Do not retry harder.

## Preserve browser focus

Owner instruction (2026-09-10): never bring browser windows/tabs to the foreground
for autonomous research or testing. Open background tabs; use DOM snapshots and
background assertions. Do not use `--focus` or activate a tab merely to obtain a
screenshot. Foreground visual verification requires an explicit owner request.
Do not switch tabs, restart the browser, or use keyboard shortcuts that steal
focus during tests. If a restricted page needs foreground interaction, stop that
path and report the limitation.

Browser Tunnel 0.3.6 adds a green idle / amber armed toolbar icon and a badge
counting armed tabs in the profile, visible without switching the current tab.
The popup and tooltip identify the tabs. The relay and extension force `open`
to remain in the background. Use this indicator, not foreground tests or desktop
notifications, to make tunnel access visible.
