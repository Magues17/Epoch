"""CS, gold, XP and vision minute by minute from Match-V5 timelines, you vs high rank on the same champion and role.

Timelines are saved raw under data/timelines/<match id>.json (gitignored); one already saved is never asked for again.
"""
import json
from pathlib import Path

from .riot_client import RiotError

MINUTE_MS = 60_000
LAST_MINUTE = 30
GAP = 10  # CS behind that counts as "falling behind"

# The four views of the minute-by-minute chart: key -> name in the selector, y axis title, the gap that counts
# as "falling behind", and the unit in the sentence. Timelines carry no vision score, so the vision view counts
# what goes into it: wards placed (trinkets, sight and control wards) plus enemy wards cleared.
METRICS = {
    "cs": {"name": "CS", "axis": "CS (average)", "gap": GAP, "unit": "CS"},
    "gold": {"name": "Gold", "axis": "Gold earned (average)", "gap": 500, "unit": "gold"},
    "xp": {"name": "XP", "axis": "XP (average)", "gap": 500, "unit": "XP"},
    "vision": {"name": "Vision", "axis": "Wards placed + cleared", "gap": 3, "unit": "wards"},
}
WARDS = {"YELLOW_TRINKET", "SIGHT_WARD", "CONTROL_WARD", "BLUE_TRINKET"}  # UNDEFINED is traps, plants and the like


def timelines_dir(data_dir):
    return Path(data_dir) / "timelines"


def fetch_timelines(match_ids, folder, client, log=print):
    """Save the timeline of every match id not saved yet. Returns how many were fetched. A match Riot
    does not have (404) is skipped and logged."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    new = 0
    for mid in dict.fromkeys(match_ids):
        path = folder / f"{mid}.json"
        if path.exists():
            continue
        try:
            tl = client.timeline(mid)
        except RiotError as e:
            if not str(e).startswith("Not found"):
                raise
            log(f"skip {mid}: {e}")
            continue
        path.write_text(json.dumps(tl), encoding="utf-8")
        new += 1
    return new


def load_timeline(folder, match_id):
    path = Path(folder) / f"{match_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def participant_id(timeline, puuid):
    for p in timeline.get("info", {}).get("participants", []):
        if p.get("puuid") == puuid:
            return p["participantId"]
    ids = timeline.get("metadata", {}).get("participants", [])
    return ids.index(puuid) + 1 if puuid in ids else None


def ward_times(timeline, pid):
    """Times (ms) of the wards this participant placed and the wards they cleared, in game order."""
    out = []
    for frame in timeline["info"]["frames"]:
        for e in frame.get("events", []):
            if ((e.get("type") == "WARD_PLACED" and e.get("creatorId") == pid and e.get("wardType") in WARDS)
                    or (e.get("type") == "WARD_KILL" and e.get("killerId") == pid)):
                out.append(e["timestamp"])
    return sorted(out)


def stat_by_minute(timeline, puuid, metric="cs"):
    """[value at minute 0, value at minute 1, ...] for one player and one of METRICS: cs (lane minions + jungle
    monsters), gold (total gold earned), xp, or vision (wards placed + cleared so far). The last frame (the moment
    the game ended, part way into a minute) is left out. [] when the player is not in it."""
    pid = participant_id(timeline, puuid)
    if pid is None:
        return []
    wards = ward_times(timeline, pid) if metric == "vision" else []
    out = []
    for frame in timeline["info"]["frames"]:
        minute = len(out)
        if frame["timestamp"] < minute * MINUTE_MS - 5_000:  # the end-of-game frame, not a whole minute
            break
        pf = frame["participantFrames"].get(str(pid))
        if pf is None:
            break
        if metric == "cs":
            out.append(pf.get("minionsKilled", 0) + pf.get("jungleMinionsKilled", 0))
        elif metric == "gold":
            out.append(pf.get("totalGold", 0))
        elif metric == "xp":
            out.append(pf.get("xp", 0))
        elif metric == "vision":
            out.append(sum(t <= frame["timestamp"] for t in wards))
        else:
            raise ValueError(f"unknown metric {metric!r}")
    return out


def cs_by_minute(timeline, puuid):
    """CS at each minute; stat_by_minute for "cs"."""
    return stat_by_minute(timeline, puuid, "cs")


def average_curve(curves, last=LAST_MINUTE):
    """Average CS at each minute 0..last over the games that lasted that long; None where no game did."""
    out = []
    for m in range(last + 1):
        vals = [c[m] for c in curves if len(c) > m]
        out.append(sum(vals) / len(vals) if vals else None)
    return out


def curves_for(rows, folder, metric="cs"):
    """Curves of one metric for game rows (from summary.game_row, which carry match_id and puuid) whose timeline
    is saved."""
    out = []
    for r in rows:
        tl = load_timeline(folder, r["match_id"])
        if tl:
            c = stat_by_minute(tl, r["puuid"], metric)
            if c:
                out.append(c)
    return out


def gap_sentence(mine, high, gap=None, metric="cs"):
    """One plain sentence: the minute the gap first passes `gap` (the metric's own by default), and the gap at
    10, 15 and 20 minutes."""
    gap = METRICS[metric]["gap"] if gap is None else gap
    unit = METRICS[metric]["unit"]
    diff = [None if a is None or b is None else b - a for a, b in zip(mine, high)]
    first = next((m for m, d in enumerate(diff) if d is not None and d > gap), None)
    last = max((m for m, d in enumerate(diff) if d is not None), default=None)

    def at(m):
        d = diff[m] if m < len(diff) else None
        if d is None:
            return f"no data at {m}"
        if round(d) == 0:
            return f"even at {m}"
        return f"{abs(round(d))} {'behind' if d > 0 else 'ahead'} at {m}"

    start = (f"You first fall more than {gap} {unit} behind at minute {first}" if first is not None
             else f"You never fall more than {gap} {unit} behind through minute {last}" if last is not None
             else "No minute-by-minute data yet")
    return f"{start}; you are {at(10)}, {at(15)} and {at(20)} minutes."
