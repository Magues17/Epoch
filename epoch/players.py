"""Anyone's games by Riot ID (NA), one folder per player under data/players/<name-tag>/ (gitignored).

One Riot key pulls any player's public match history, so a friend needs no key of their own.
"""
import json
import re
from pathlib import Path

from .riot_client import RiotClient, split_riot_id

GAMES = 20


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


def load_player(riot_id, data_dir, client=None, count=GAMES, log=print):
    """Save the player's last `count` games under data/players/<slug>/; a match already saved is not asked for again."""
    name, tag = parse_riot_id(riot_id)
    client = client or RiotClient()
    account = client.account_by_riot_id(name, tag)
    folder = players_dir(data_dir) / player_slug(account.get("gameName") or name, account.get("tagLine") or tag)
    matches = folder / "matches"
    matches.mkdir(parents=True, exist_ok=True)
    (folder / "account.json").write_text(json.dumps(account), encoding="utf-8")
    ids = client.match_ids(account["puuid"], count=count)
    new = 0
    for mid in ids:
        path = matches / f"{mid}.json"
        if path.exists():
            continue
        path.write_text(json.dumps(client.match(mid)), encoding="utf-8")
        new += 1
    log(f"{account.get('gameName', name)}#{account.get('tagLine', tag)}: {len(ids)} games, {new} new")
    return folder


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

