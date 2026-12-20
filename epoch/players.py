"""Anyone's games by Riot ID (NA), one folder per player under data/players/<name-tag>/ (gitignored).

One Riot key pulls any player's public match history, so a friend needs no key of their own. A player already
saved is pulled incrementally: only the games since the newest saved one are asked for.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from .riot_client import RiotClient, split_riot_id
from .summary import is_remake
from .timelines import fetch_timelines, timelines_dir

GAMES = 20  # a player not saved yet: this many of the latest games
PAGE = 100  # Match-V5 gives at most 100 match ids a request


def parse_riot_id(text):
    """'Name#TAG' -> (name, tag). Riot rules: name 3-16 characters, tag 3-5 letters or digits."""
    if not isinstance(text, str):
        raise ValueError("Riot ID must look like Name#TAG")
    name, tag = split_riot_id(text.strip())
    name, tag = name.strip(), tag.strip()
    if not 3 <= len(name) <= 16 or "#" in name or any(not c.isprintable() for c in name):
        raise ValueError(f"Riot ID name must be 3-16 characters, got {name!r}")
    if not 3 <= len(tag) <= 5 or not tag.isalnum():
        raise ValueError(f"Riot ID tag must be 3-5 letters or digits, got {tag!r}")
    return name, tag


def player_slug(name, tag):
    """Folder name: lower case, anything but letters and digits becomes '_' (no dots or slashes, so no path tricks)."""
    clean = lambda s: re.sub(r"[^\w]+", "_", s.lower()).strip("_") or "_"
    return f"{clean(name)}-{clean(tag)}"


def players_dir(data_dir):
    return Path(data_dir) / "players"


def newest_saved(matches_dir):
    """gameCreation (milliseconds since 1970) of the newest match saved in a folder; None when there is none."""
    # ponytail: reads every saved match; keep the number in a small file if a player reaches thousands of games.
    times = [json.loads(p.read_text(encoding="utf-8")).get("info", {}).get("gameCreation")
             for p in Path(matches_dir).glob("*.json")]
    return max((t for t in times if t is not None), default=None)


def load_player(riot_id, data_dir, client=None, count=GAMES, log=print):
    """Pull a player's games into data/players/<slug>/ and return {"folder", "label", "new"} (new: games saved now).

    A player not saved yet: the last `count` games. A saved player: only the games since the newest saved one
    (Match-V5 startTime), and the account is read from the folder, so a pull that finds nothing new is one request,
    the match id list. A match already saved is never asked for again. The timeline of each new game (remakes left
    out) is saved once under data/timelines/. Games are saved oldest first, each after its timeline, so a pull that
    stops half way is continued by the next one."""
    name, tag = parse_riot_id(riot_id)
    client = client or RiotClient(log=log)
    folder = players_dir(data_dir) / player_slug(name, tag)
    if (folder / "account.json").exists():  # the PUUID of a saved player does not change: no account request
        account = json.loads((folder / "account.json").read_text(encoding="utf-8"))
    else:
        account = client.account_by_riot_id(name, tag)
        folder = players_dir(data_dir) / player_slug(account.get("gameName") or name, account.get("tagLine") or tag)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "account.json").write_text(json.dumps(account), encoding="utf-8")
    matches = folder / "matches"
    matches.mkdir(parents=True, exist_ok=True)
    label = f"{account.get('gameName', name)}#{account.get('tagLine', tag)}"
    since = newest_saved(matches)
    if since is None:
        log(f"{label}: nothing saved yet, asking for the last {count} games")
        ids = client.match_ids(account["puuid"], count=count)
    else:
        log(f"{label}: newest saved game is from {datetime.fromtimestamp(since / 1000):%Y-%m-%d %H:%M}, "
            f"asking only for games since then")
        ids, start = [], 0
        while True:
            page = client.match_ids(account["puuid"], count=PAGE, start=start, start_time=since // 1000)
            ids += page
            if len(page) < PAGE:
                break
            start += PAGE
    new = [mid for mid in ids if not (matches / f"{mid}.json").exists()]
    timelines = 0
    for mid in reversed(new):  # ids come newest first
        match = client.match(mid)
        if not is_remake(match):
            timelines += fetch_timelines([mid], timelines_dir(data_dir), client, log=log)
        (matches / f"{mid}.json").write_text(json.dumps(match), encoding="utf-8")
    log(f"{pulled_line(label, len(new))} ({len(ids) - len(new)} of the {len(ids)} listed already saved; "
        f"{len(new)} match and {timelines} timeline requests)")
    return {"folder": folder, "label": label, "new": len(new)}


def pulled_line(label, new):
    """The small status line after a pull: 'KONNOR#1983: 2 new games pulled'."""
    return f"{label}: " + (f"{new} new game{'' if new == 1 else 's'} pulled" if new else "no new games")


def file_log(path):
    """A log function that adds one dated line to a file (data/pull.log). Requests are logged by path; no key."""
    path = Path(path)

    def log(message):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    return log


def list_players(data_dir):
    """[{label, dir}] for every loaded player. The older data/ root (epoch pull) counts too, unless the same
    player is also in data/players/."""
    found, seen = [], set()
    folders = sorted(p for p in players_dir(data_dir).glob("*") if (p / "account.json").exists())
    for folder in folders + ([Path(data_dir)] if (Path(data_dir) / "account.json").exists() else []):
        acc = json.loads((folder / "account.json").read_text(encoding="utf-8"))
        if acc.get("puuid") in seen:
            continue
        seen.add(acc.get("puuid"))
        found.append({"label": f"{acc.get('gameName')}#{acc.get('tagLine')}", "dir": folder})
    return found

