# Epoch

Epoch is a personal, private-use Python tool, and the product named on a Riot personal API key application. After the owner's games it pulls his own League of Legends match history (Riot ID KONNOR#1983, region NA) from the Riot API and compares his stats (CS, gold, XP and vision at set minutes) to high-rank averages.

- **Post-game only.** It never runs during a match, reads nothing from the game client, and does not play the game.
- **Personal.** One player's own matches. It is not offered or shared as a service, has no users other than its owner, and does not redistribute Riot data.

## Status

Skeleton: the Riot client and a `pull` command that lists recent match ids. The stat comparison is not built yet.

## Use

Python 3.10+, no third-party packages.

```
python -m epoch pull --riot-id KONNOR#1983 --count 5
python -m unittest discover -s tests
```

Under the stats the page draws average CS at each minute (0 to 30), you vs high rank on the same champion and role, from Match-V5 timelines saved under `data/timelines/` (gitignored; fetched once per match).

Desktop app (Windows, PySide6, started the way ARC is): one time, `python -m venv .venv` and `.venv\Scripts\python -m pip install PySide6`, then `powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1` puts an "Epoch" shortcut on the desktop that runs `.venv\Scripts\pythonw.exe -m epoch.desktop`: a window with the same Riot ID box, Player and Champion picks, stat table, Biggest gaps and CS chart as the page, no console. From a terminal: `.venv\Scripts\python -m epoch.desktop`.

The web page still works: `python -m epoch app`, or `make_shortcut.ps1 -Web` for the old shortcut that starts it in the background on http://127.0.0.1:8501 with no console window (log in `data/app.log`) and opens the browser. Icon: `assets/epoch.ico` (redraw with `python scripts/make_icon.py`).

The Riot key is read at runtime from `C:\Users\mikel\.jobatory-secrets\riot-key.txt` (one line; override the path with `EPOCH_RIOT_KEY_FILE`). It is sent only in the `X-Riot-Token` header and is never printed, logged or committed.

## Riot API

- Account-V1 by Riot ID and Match-V5 (ids, match, timeline), all on the `americas` regional route (NA).
- Rate limits: on HTTP 429 the client waits the `Retry-After` seconds and retries; 5xx gets a short backoff. 401/403 means the key is missing, expired or rejected.
