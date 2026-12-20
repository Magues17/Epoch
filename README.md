# Epoch

Epoch is a personal, private-use Python tool, and the product named on a Riot personal API key application. After the owner's games it pulls his own League of Legends match history (Riot ID KONNOR#1983, region NA) from the Riot API and compares his stats (CS, gold, XP and vision at set minutes) to high-rank averages.

- **Post-game only.** It never runs during a match, reads nothing from the game client, and does not play the game.
- **Personal.** One player's own matches. It is not offered or shared as a service, has no users other than its owner, and does not redistribute Riot data.

## Status

Working, for the owner's own games after they are played. Epoch pulls his new games and their timelines, and compares his stats with NA Master+ games on the same champion and role: the stat table, Biggest gaps, minute-by-minute charts (CS, gold, XP, vision), and the Matches, Trend, Deaths, Goals and Build views, in a desktop window and a local web page. At the top of both, an after-game card sums up his newest game in a few plain lines: the result, the two stats furthest below high rank in that game, the one stat furthest above it, and one concrete thing to try next game. The card is built from fixed rules on the numbers (the target is halfway between that game and high rank, rounded toward high rank); there is no AI call. Nothing runs during a match.

## Use

Python 3.10+, no third-party packages.

```
python -m epoch pull --riot-id KONNOR#1983 --count 5
python -m unittest discover -s tests
```

High-rank baseline: `python -m epoch baseline --player KONNOR#1983` saves NA Master+ ranked solo games on each of the player's champions and roles until there are 50 of each (`--per-champ N` for another count, `--champion Malzahar` for one champion, `--max-minutes` for the time limit, default 15). Every request goes through the client's rate limit spacing. What is fetched stays under `data/baseline/` (gitignored): `seen.txt` (match ids already looked at, never asked for twice), `rows.jsonl` (the stat rows of every player in every match looked at, so a champion added later starts from what is already there) and `matches/` (raw matches with a target champion). A Master+ player seen on a target champion is followed further back in their history. One player counts for at most 10 games on one champion (the newest ones), so no single player makes up the baseline.

The stat set depends on the role (the window and the page say which one is in use, above the table). Support (UTILITY): vision score per minute, wards placed and wards cleared per 10 minutes, kill participation, assists and deaths first, then KDA and win rate; no CS, gold or XP. Laner and jungle (every other role): CS, gold and XP per minute first, then KDA, deaths, vision, damage share, kill participation and win rate. Biggest gaps is taken from the role's set, and a gap on one of its first stats counts double. The high-rank side is only games on the same champion in the same role. A game picked in Matches is read with the set of that game's role. High-rank rows saved before XP and ward counts were kept do not have them: `python -m epoch baseline` fetches those games once more (until then the line above the table says how many games a stat is from).

Under every comparison (the stat table, Biggest gaps, the CS chart) the window and the page write the sample size, "you: N games, high rank: M games", and flag it "Low confidence" when either side is under 10 games. For the CS chart the count is the games that have minute-by-minute data.

Under the stats the page draws one minute-by-minute chart (0 to 30), you vs high rank on the same champion and role, from Match-V5 timelines saved under `data/timelines/` (gitignored; fetched once per match). A selector above it picks the view: CS, Gold (total gold earned), XP, or Vision. Timelines carry no vision score, so the Vision view counts what goes into it: wards placed (trinkets, sight and control wards) plus enemy wards cleared.

Trend (a third tab in the window, a section at the foot of the page): for the loaded player, one chart each for CS per minute, deaths, KDA, vision score per minute and gold per minute over his saved games, oldest to newest. Each point is the average of that game and the games before it, 5 at most (the first four points average the fewer games there are). The flat line is the high-rank average on the same champion and role; Champion and Role picks filter the games. Under each chart a sentence says whether the gap is closing, widening or about the same (the gap after the first 5 games against the gap now, so it takes 6 games). Over more than one champion or role the flat line is the baselines weighted by the games played on each, and the sentence measures each end against high rank on those games' own champions and roles, so that switching champions does not read as a gap moving.

Deaths (a fourth tab in the window, a section at the foot of the page): from the CHAMPION_KILL events of the saved timelines where the loaded player is the victim, a dot for each death on a plain outline of Summoner's Rift drawn from coordinates (border, bases, lanes, river; no Riot art), colored by minute, and his deaths a game in each minute bucket (0-5, 5-10, 10-15, 15-20, 20+) next to the high-rank deaths a game on the same champion and role. Champion and Role picks filter the games; over a mix the high-rank side is weighted by the games played on each, as in Trend. Only games with a saved timeline count (the line above the map says how many are left out), and a sentence under the bars names the bucket with the biggest gap. The window reads the timelines when the tab is opened.

Goals (a fifth tab in the window, a section at the foot of the page): for one champion and role, up to 3 targets such as CS at 10 min >= 70, deaths <= 4 or vision score per minute >= 1.0 (a support gets no CS or gold goals). For each goal the view counts how many of the last 10 games on that champion and role hit it, with a check or a cross per game, newest first; CS at 10 minutes is read from the saved timeline, and a game without one counts as no data. Under the goals it suggests a starting target from the biggest current gap: of the stats without a goal, the one where your average over those games is furthest behind the high-rank average on the same champion and role (as a share of it), with the target halfway between the two, rounded toward high rank. Goals are saved per player, champion and role in `data/goals.json` (gitignored).

Build (a sixth tab in the window, a section at the foot of the page): for one champion and role, from the ITEM_PURCHASED and SKILL_LEVEL_UP events of the saved timelines, the player's most common 1st, 2nd and 3rd completed item with how many games and the average minute he finished it, and his most common skill max order (Q, W and E by the time each reached 5 points), next to the same for high rank on the same champion and role, with a sentence per item and one for the max order. A purchase taken back (ITEM_UNDO) does not count. Completed means bought in the shop, built from other items and building into nothing more that can be bought; boots, consumables, trinkets and components are left out. Item names come from Riot's Data Dragon `item.json` (public, no key), fetched once into `data/ddragon/item.json` (gitignored); when it is not there yet the tab and the section show a button that fetches it.

Desktop app (Windows, PySide6, started the way ARC is): one time, `python -m venv .venv` and `.venv\Scripts\python -m pip install PySide6`, then `powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1` puts an "Epoch" shortcut on the desktop that runs `.venv\Scripts\pythonw.exe -m epoch.desktop`: a window with the same Riot ID box, Player and Champion picks, stat table, Biggest gaps and minute-by-minute chart as the page, no console. From a terminal: `.venv\Scripts\python -m epoch.desktop`.

New games only: when the desktop window opens, and when Load is pressed in the window or on the page, Epoch asks Riot only for the games newer than the newest one already saved for that player (the Match-V5 `startTime` filter) and saves each new game with its timeline, once. The window does this on a background thread: it opens with what is saved, draws again when new games came in, and a small line under the Player pick says what happened ("KONNOR#1983: 2 new games pulled", or "no new games"). A saved player's account is read from `data/players/`, so a pull that finds nothing new is one request, the match id list; a match or timeline already saved is never asked for again. A player not saved yet gets the last 20 games. Every request is written by path (never the key) to `data/pull.log`.

The web page still works: `python -m epoch app`, or `make_shortcut.ps1 -Web` for the old shortcut that starts it in the background on http://127.0.0.1:8501 with no console window (log in `data/app.log`) and opens the browser. Icon: `assets/epoch.ico` (redraw with `python scripts/make_icon.py`).

The Riot key is read at runtime from `C:\Users\mikel\.jobatory-secrets\riot-key.txt` (one line; override the path with `EPOCH_RIOT_KEY_FILE`). It is sent only in the `X-Riot-Token` header and is never printed, logged or committed.

## Riot API

- Account-V1 by Riot ID and Match-V5 (ids, match, timeline), all on the `americas` regional route (NA).
- Rate limits: on HTTP 429 the client waits the `Retry-After` seconds and retries; 5xx gets a short backoff. 401/403 means the key is missing, expired or rejected.
