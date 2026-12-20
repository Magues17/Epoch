"""High-rank baseline from Riot itself: NA Master/Grandmaster/Challenger ranked solo games on your champions.

Players come from League-V4 (na1). Their recent ranked solo games come from Match-V5 (americas). Every
participant in those games who played one of your champions in your role on it counts (they are all in a
Master+ lobby). Matches with a target in them are saved raw under data/baseline/matches (gitignored); seen.txt
keeps every match id already looked at so a second run never asks twice, and rows.jsonl keeps the stat rows of
every player in every match looked at, so a champion added later is served from what was already fetched.

A blind walk down the ladder finds a given champion in about 1 match in 80, so a high-rank player seen on a
target champion is followed: more of that player's history is looked at. One player counts for at most
MAX_PER_PLAYER games on one champion (the newest ones), so that no single player makes up the baseline.
"""
import json
import time
from collections import Counter, deque
from pathlib import Path

from .riot_client import RiotClient, RiotError
from .summary import game_row

LEAGUES = ["challengerleagues", "grandmasterleagues", "masterleagues"]
RANKED_SOLO = 420
PER_CHAMP = 50       # high-rank games wanted per champion and role (epoch baseline --per-champ)
MAX_PER_PLAYER = 10  # one player counts for at most this many games on one champion
FOLLOW_GAMES = 100   # how far back a followed player's ranked history is looked at (the Match-V5 maximum)
MISS_STREAK = 15     # stop following after this many games in a row without a target champion


def high_rank_puuids(platform):
    """Challenger first, then Grandmaster, then Master; highest LP first inside each."""
    out = []
    for league in LEAGUES:
        entries = platform.get(f"/lol/league/v4/{league}/by-queue/RANKED_SOLO_5x5").get("entries", [])
        out += [e["puuid"] for e in sorted(entries, key=lambda e: -e.get("leaguePoints", 0)) if e.get("puuid")]
    return out


def match_rows(match):
    """A row for every participant with a team position; none for a remake."""
    rows = []
    for p in match["info"]["participants"]:
        if p.get("teamPosition"):
            r = game_row(match, p["puuid"])
            if r and not r["remake"]:
                rows.append(r)
    return rows


def baseline_rows(match, targets):
    """Rows for every participant on a target champion in the target role (targets: {champion: role})."""
    return [r for r in match_rows(match) if targets.get(r["champion"]) == r["role"]]


def cached_rows(base_dir):
    """Every row in rows.jsonl (one line per match looked at). A line cut short by a stopped run is skipped."""
    path = Path(base_dir) / "rows.jsonl"
    rows = []
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rows += json.loads(line)["rows"]
                except (ValueError, KeyError):
                    continue
    return rows


def stale_matches(base_dir, targets):
    """Match ids of cached target rows that were saved before XP and ward counts were kept and have no raw match
    saved. Asking for such a match once more saves it raw, and load_baseline then reads the full row from it."""
    matches_dir = Path(base_dir) / "matches"
    stale = dict.fromkeys(r["match_id"] for r in cached_rows(base_dir)
                          if targets.get(r["champion"]) == r["role"] and r.get("wards_placed_10") is None)
    return [mid for mid in stale if not (matches_dir / f"{mid}.json").exists()]


def load_baseline(base_dir, targets):
    """{champion: [rows]} from the saved baseline matches and the row cache. A game counts once, and one player
    counts for at most MAX_PER_PLAYER games on a champion: the newest ones."""
    by_champ = {c: [] for c in targets}
    have = set()
    for path in sorted((Path(base_dir) / "matches").glob("*.json")):
        for r in baseline_rows(json.loads(path.read_text(encoding="utf-8")), targets):
            by_champ[r["champion"]].append(r)
            have.add((r["match_id"], r["puuid"]))
    for r in cached_rows(base_dir):
        if targets.get(r["champion"]) == r["role"] and (r["match_id"], r["puuid"]) not in have:
            by_champ[r["champion"]].append(r)
            have.add((r["match_id"], r["puuid"]))
    for champ, rows in by_champ.items():
        kept, per_player = [], Counter()
        for r in sorted(rows, key=lambda r: r["created"], reverse=True):
            per_player[r["puuid"]] += 1
            if per_player[r["puuid"]] <= MAX_PER_PLAYER:
                kept.append(r)
        by_champ[champ] = kept
    return by_champ


def collect(targets, base_dir, per_champ=PER_CHAMP, max_minutes=15, games_per_player=20,
            platform=None, regional=None, log=print, clock=time.monotonic):
    base_dir = Path(base_dir)
    matches_dir = base_dir / "matches"
    matches_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "targets.json").write_text(json.dumps(targets, indent=1), encoding="utf-8")
    seen_file = base_dir / "seen.txt"
    seen = set(seen_file.read_text(encoding="utf-8").split()) if seen_file.exists() else set()
    saved = load_baseline(base_dir, targets)
    counts = {c: len(rs) for c, rs in saved.items()}
    by_player = Counter((r["puuid"], r["champion"]) for rs in saved.values() for r in rs)
    full = lambda: all(n >= per_champ for n in counts.values())
    log(f"start: {counts}")
    stale = stale_matches(base_dir, targets)
    if full() and not stale:  # nothing to ask Riot for
        log("done: 0 matches looked at this run; all targets full")
        return counts
    platform = platform or RiotClient(region="na1")
    regional = regional or RiotClient()
    deadline = clock() + max_minutes * 60
    stop = lambda: full() or clock() > deadline
    refreshed = 0
    for mid in stale:  # games counted already, saved without XP and ward counts: fetch them again, keep them raw
        if clock() > deadline:
            break
        try:
            (matches_dir / f"{mid}.json").write_text(json.dumps(regional.match(mid)), encoding="utf-8")
            refreshed += 1
        except RiotError as e:
            log(f"skip {mid}: {e}")
    if stale:
        log(f"refreshed {refreshed} of {len(stale)} saved games that had no XP or ward counts")
    if full():
        log("done: 0 matches looked at this run; all targets full")
        return counts
    ladder = high_rank_puuids(platform)
    on_ladder = set(ladder)
    wanted = lambda puuid: [c for c in targets if counts[c] < per_champ and 0 < by_player[(puuid, c)] < MAX_PER_PLAYER]
    to_follow = deque(dict.fromkeys(p for p, _ in by_player if p in on_ladder and wanted(p)))
    followed = set()
    fetched = 0
    with seen_file.open("a", encoding="utf-8") as seen_out, (base_dir / "rows.jsonl").open("a", encoding="utf-8") as rows_out:
        def look(mid):
            """Fetch one match, cache its rows and count the target rows in it. Returns those rows."""
            nonlocal fetched
            try:
                match = regional.match(mid)
            except RiotError as e:
                log(f"skip {mid}: {e}")
                return []
            seen.add(mid)
            seen_out.write(mid + "\n")
            fetched += 1
            rows = match_rows(match)
            rows_out.write(json.dumps({"match_id": mid, "rows": rows}) + "\n")
            hits = [r for r in rows if targets.get(r["champion"]) == r["role"]]
            if hits:
                (matches_dir / f"{mid}.json").write_text(json.dumps(match), encoding="utf-8")
            for r in hits:
                if by_player[(r["puuid"], r["champion"])] < MAX_PER_PLAYER:  # past that the player counts no more
                    counts[r["champion"]] += 1
                by_player[(r["puuid"], r["champion"])] += 1
                if r["puuid"] in on_ladder and r["puuid"] not in followed and r["puuid"] not in to_follow:
                    to_follow.append(r["puuid"])
            if fetched % 25 == 0:
                seen_out.flush()
                rows_out.flush()
                log(f"{fetched} matches looked at: {counts}")
            return hits

        def ids_of(puuid, count):
            try:
                return regional.match_ids(puuid, count=count, queue=RANKED_SOLO)
            except RiotError as e:
                log(f"skip player: {e}")
                return []

        def follow(puuid):
            followed.add(puuid)
            if not wanted(puuid):
                return
            misses = 0
            for mid in ids_of(puuid, FOLLOW_GAMES):
                if stop() or not wanted(puuid) or misses >= MISS_STREAK:
                    break
                if mid not in seen:
                    misses = 0 if any(r["puuid"] == puuid for r in look(mid)) else misses + 1

        for puuid in ladder:
            while to_follow and not stop():
                follow(to_follow.popleft())
            if stop():
                break
            for mid in ids_of(puuid, games_per_player):
                if stop():
                    break
                if mid not in seen:
                    look(mid)
        while to_follow and not stop():  # players found on the last walk
            follow(to_follow.popleft())
    log(f"done: {fetched} matches looked at this run; " + ("all targets full" if full() else "stopped at time limit or out of players"))
    return counts
