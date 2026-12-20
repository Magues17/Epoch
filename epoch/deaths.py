"""The Deaths view: where on Summoner's Rift the player died and in which minutes, from the CHAMPION_KILL events
of saved Match-V5 timelines where he is the victim, against the high-rank average on the same champion and role.
Used by the desktop window and the page. Only saved timelines are read; nothing is asked of Riot here.

The map is a plain outline drawn from coordinates (border, bases, lanes, river), not Riot art.
"""
import json
import math
from collections import Counter
from pathlib import Path

from . import trend
from .timelines import MINUTE_MS, participant_id

MAP_MAX = 14900  # Summoner's Rift coordinates run from about 0 to 14900 on both axes; blue base bottom left
# minute buckets: (first minute, minute it ends before or None, label)
BUCKETS = [(0, 5, "0-5"), (5, 10, "5-10"), (10, 15, "10-15"), (15, 20, "15-20"), (20, None, "20+")]
LABELS = [b[2] for b in BUCKETS]
COLORS = ["#2a9d8f", "#8ab17d", "#e9c46a", "#f4a261", "#e76f51"]  # one per bucket, early to late
MORE = 0.25  # deaths a game above high rank in a bucket that count as "more than high rank"


def bucket_of(timestamp_ms):
    """Index in BUCKETS of the minute a death at this time (ms) falls in."""
    minute = timestamp_ms / MINUTE_MS
    return next(i for i, (lo, hi, _) in enumerate(BUCKETS) if hi is None or minute < hi)


def death_events(timeline, puuid):
    """[{"t": ms, "x", "y", "bucket"}] for every CHAMPION_KILL in this timeline where the player is the victim,
    in game order. [] when he did not die or is not in it."""
    pid = participant_id(timeline, puuid)
    if pid is None:
        return []
    out = []
    for frame in timeline["info"]["frames"]:
        for e in frame.get("events", []):
            if e.get("type") == "CHAMPION_KILL" and e.get("victimId") == pid:
                pos = e.get("position") or {}
                out.append({"t": e["timestamp"], "x": pos.get("x"), "y": pos.get("y"), "bucket": bucket_of(e["timestamp"])})
    return out


_cache = {}  # (folder, match id, puuid) -> death events; only timelines that are saved are kept


def game_deaths(folder, match_id, puuid):
    """The player's deaths in one game from its saved timeline, or None when the timeline is not saved."""
    key = (str(folder), match_id, puuid)
    if key not in _cache:
        path = Path(folder) / f"{match_id}.json"
        if not path.exists():
            return None
        _cache[key] = death_events(json.loads(path.read_text(encoding="utf-8")), puuid)
    return _cache[key]


def per_game(rows, folder):
    """[(row, deaths)] for the game rows whose timeline is saved."""
    out = []
    for r in rows:
        d = game_deaths(folder, r["match_id"], r["puuid"])
        if d is not None:
            out.append((r, d))
    return out


def counts(games):
    """Deaths in each bucket over these [(row, deaths)], all games added up."""
    c = Counter(e["bucket"] for _, deaths in games for e in deaths)
    return [c[i] for i in range(len(BUCKETS))]


def per_game_average(games):
    """Average deaths a game in each bucket, or None when there are no games."""
    return [n / len(games) for n in counts(games)] if games else None


def reference(games, base_for, folder):
    """The high-rank deaths a game in each bucket for the champions and roles of these [(row, deaths)]:
    ([value per bucket] or None, high-rank games behind it, [(champion, role)] without any high-rank timeline).
    Over a mix each pair is weighted by how many of the player's games were on it, as in the Trend view."""
    pairs = Counter((r["champion"], r["role"]) for r, _ in games)
    avgs, missing, high_n = {}, [], 0
    for pair in pairs:
        high = per_game(base_for(*pair), folder)
        if high:
            avgs[pair] = per_game_average(high)
            high_n += len(high)
        else:
            missing.append(pair)
    used = sum(pairs[p] for p in avgs)
    if not used:
        return None, 0, sorted(missing)
    return [sum(avgs[p][i] * pairs[p] for p in avgs) / used for i in range(len(BUCKETS))], high_n, sorted(missing)


def sentence(mine_counts, mine_avg, high_avg):
    """Where most of the player's deaths fall, and the bucket where he dies most above high rank."""
    total = sum(mine_counts)
    if mine_avg is None:
        return "No saved timelines for these games yet."
    if not total:
        return "No deaths in these games."
    top = max(range(len(BUCKETS)), key=lambda i: (mine_counts[i], -i))
    out = f"Most of your deaths come at {LABELS[top]} minutes ({mine_counts[top]} of {total})."
    if high_avg is None:
        return out + " No high-rank timelines saved for these games, so there is nothing to compare with."
    over = [(mine_avg[i] - high_avg[i], i) for i in range(len(BUCKETS))]
    gap, i = max(over, key=lambda g: (g[0], -g[1]))
    if gap < MORE:
        return out + " In no minute bucket do you die clearly more than high rank (a quarter of a death a game or more)."
    return out + (f" The biggest gap to high rank is at {LABELS[i]} minutes: {mine_avg[i]:.1f} deaths a game "
                  f"against {high_avg[i]:.1f}.")


def view(rows, base_for, folder, champion=None, role=None):
    """Everything the Deaths view draws for one pick of champion and role (None = all)."""
    picked = trend.pick(rows, champion, role)
    games = per_game(picked, folder)
    mine_counts, mine_avg = counts(games), per_game_average(games)
    high_avg, high_n, missing = reference(games, base_for, folder) if games else (None, 0, [])
    points = [{"x": e["x"], "y": e["y"], "bucket": e["bucket"], "minute": e["t"] / MINUTE_MS, "match_id": r["match_id"]}
              for r, deaths in games for e in deaths if e["x"] is not None and e["y"] is not None]
    return {"champion": champion, "role": role, "picked": len(picked), "mine_n": len(games), "points": points,
            "counts": mine_counts, "mine_avg": mine_avg, "high_avg": high_avg, "high_n": high_n, "missing": missing,
            "sentence": sentence(mine_counts, mine_avg, high_avg)}


def caption(name, v):
    """The line above the map: whose deaths, from how many games, which pick."""
    where = f"{v['champion'] or 'all champions'}, {v['role'] or 'all roles'}"
    if not v["picked"]:
        return f"{name}: no saved games on {where}."
    gone = v["picked"] - v["mine_n"]
    return (f"{name}: {sum(v['counts'])} deaths in {v['mine_n']} game{'' if v['mine_n'] == 1 else 's'} on {where}, "
            f"from saved minute-by-minute timelines. Remakes left out."
            + (f" {gone} game{' has' if gone == 1 else 's have'} no saved timeline and {'is' if gone == 1 else 'are'} "
               f"left out." if gone else "")
            + " Blue base is bottom left, red base top right; a dot is where you died, whichever side you were on.")


def missing_note(v):
    """Which picked champions and roles have no high-rank timelines, or '' when every one has."""
    if not v["missing"]:
        return ""
    pairs = ", ".join(f"{c} {r}" for c, r in v["missing"])
    if v["high_avg"] is None:
        return f"No high-rank timelines saved yet for {pairs}: there is no high-rank average."
    return f"No high-rank timelines saved yet for {pairs}: the high-rank average leaves them out."


def table(v):
    """One row per bucket: (minutes, your deaths in all, you a game, high rank a game or None)."""
    if v["mine_avg"] is None:
        return []
    return [(LABELS[i], v["counts"][i], v["mine_avg"][i], v["high_avg"][i] if v["high_avg"] else None)
            for i in range(len(BUCKETS))]


def _arc(cx, cy, r, a0, a1, steps=12):
    return [(round(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / steps))),
             round(cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / steps)))) for k in range(steps + 1)]


def outline():
    """The plain map outline as [(kind, [(x, y), ...])] polylines in map coordinates: the border, the two bases,
    the three lanes and the two banks of the river. Drawn from coordinates; no Riot art."""
    m, lane, base = MAP_MAX, 1500, 4300
    return [
        ("border", [(0, 0), (m, 0), (m, m), (0, m), (0, 0)]),
        ("base", _arc(0, 0, base, 0, 90)),  # blue
        ("base", _arc(m, m, base, 180, 270)),  # red
        ("lane", [(lane, base), (lane, m - lane), (m - base, m - lane)]),  # top
        ("lane", [(3040, 3040), (m - 3040, m - 3040)]),  # middle
        ("lane", [(base, lane), (m - lane, lane), (m - lane, m - base)]),  # bottom
        ("river", [(lane, m - lane - 900), (m - lane - 900, lane)]),
        ("river", [(lane + 900, m - lane), (m - lane, lane + 900)]),
    ]
