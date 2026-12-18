"""High-rank baseline from Riot itself: NA Master/Grandmaster/Challenger ranked solo games on your champions.

Players come from League-V4 (na1). Their recent ranked solo games come from Match-V5 (americas). Every
participant in those games who played one of your champions in your role on it counts (they are all in a
Master+ lobby). Matches are saved raw under data/baseline/matches (gitignored); seen.txt keeps every match id
already looked at so a second run never asks twice.
"""
import json
import time
from pathlib import Path

from .riot_client import RiotClient, RiotError
from .summary import game_row

LEAGUES = ["challengerleagues", "grandmasterleagues", "masterleagues"]
RANKED_SOLO = 420


def high_rank_puuids(platform):
    """Challenger first, then Grandmaster, then Master; highest LP first inside each."""
    out = []
    for league in LEAGUES:
        entries = platform.get(f"/lol/league/v4/{league}/by-queue/RANKED_SOLO_5x5").get("entries", [])
        out += [e["puuid"] for e in sorted(entries, key=lambda e: -e.get("leaguePoints", 0)) if e.get("puuid")]
    return out


def baseline_rows(match, targets):
    """Rows for every participant on a target champion in the target role (targets: {champion: role})."""
    rows = []
    for p in match["info"]["participants"]:
        if p["championName"] in targets and targets[p["championName"]] == p.get("teamPosition"):
            r = game_row(match, p["puuid"])
            if r and not r["remake"]:
                rows.append(r)
    return rows


def load_baseline(base_dir, targets):
    """{champion: [rows]} from the saved baseline matches."""
    by_champ = {c: [] for c in targets}
    for path in sorted((Path(base_dir) / "matches").glob("*.json")):
        for r in baseline_rows(json.loads(path.read_text(encoding="utf-8")), targets):
            by_champ[r["champion"]].append(r)
    return by_champ


def collect(targets, base_dir, per_champ=30, max_minutes=15, games_per_player=20,
            platform=None, regional=None, log=print, clock=time.monotonic):
    base_dir = Path(base_dir)
    matches_dir = base_dir / "matches"
    matches_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "targets.json").write_text(json.dumps(targets, indent=1), encoding="utf-8")
    seen_file = base_dir / "seen.txt"
    seen = set(seen_file.read_text(encoding="utf-8").split()) if seen_file.exists() else set()
    counts = {c: len(rs) for c, rs in load_baseline(base_dir, targets).items()}
    platform = platform or RiotClient(region="na1")
    regional = regional or RiotClient()
    deadline = clock() + max_minutes * 60
    full = lambda: all(n >= per_champ for n in counts.values())
    fetched = 0
    log(f"start: {counts}")
    with seen_file.open("a", encoding="utf-8") as seen_out:
        for puuid in high_rank_puuids(platform):
            if full() or clock() > deadline:
                break
            try:
                ids = regional.match_ids(puuid, count=games_per_player, queue=RANKED_SOLO)
            except RiotError as e:
                log(f"skip player: {e}")
                continue
            for mid in ids:
                if full() or clock() > deadline:
                    break
                if mid in seen:
                    continue
                try:
                    match = regional.match(mid)
                except RiotError as e:
                    log(f"skip {mid}: {e}")
                    continue
                seen.add(mid)
                seen_out.write(mid + "\n")
                fetched += 1
                rows = [r for r in baseline_rows(match, targets) if counts[r["champion"]] < per_champ]
                if rows:
                    (matches_dir / f"{mid}.json").write_text(json.dumps(match), encoding="utf-8")
                    for r in rows:
                        counts[r["champion"]] += 1
                if fetched % 25 == 0:
                    seen_out.flush()
                    log(f"{fetched} matches looked at: {counts}")
    log(f"done: {fetched} matches looked at this run; " + ("all targets full" if full() else "stopped at time limit or out of players"))
    return counts
