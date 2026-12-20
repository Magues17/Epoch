"""Goals: up to 3 targets per champion and role (CS at 10 minutes >= 70, deaths <= 4, vision per minute >= 1.0),
how many of the last 10 games on that champion and role hit each one, and a suggested starting target from the
biggest current gap: halfway between the player's average and the high-rank average. Saved in data/goals.json
(gitignored). Used by the desktop window and the page."""
import json
import math
from pathlib import Path

from . import timelines

MAX_GOALS = 3  # per player, champion and role
LAST = 10  # the goals are counted over this many of the newest games on the champion and role
CS_MINUTE = 10  # "CS at 10 min" is read from the saved timeline at this minute

# key -> label, higher_is_better, step (targets are rounded to it), format (and "avg", the format of an average when
# it differs), and the row field it is read from (None: from the timeline). A support is not set goals on CS or gold.
STATS = {
    "cs10": {"label": "CS at 10 min", "higher": True, "step": 1, "fmt": "{:.0f}", "avg": "{:.1f}", "field": None},
    "cs_min": {"label": "CS per minute", "higher": True, "step": 0.1, "fmt": "{:.1f}", "field": "cs_min"},
    "gold_min": {"label": "Gold per minute", "higher": True, "step": 5, "fmt": "{:.0f}", "field": "gold_min"},
    "deaths": {"label": "Deaths", "higher": False, "step": 1, "fmt": "{:.0f}", "avg": "{:.1f}", "field": "d"},
    "kda": {"label": "KDA", "higher": True, "step": 0.1, "fmt": "{:.1f}", "field": "kda"},
    "vision_min": {"label": "Vision score per minute", "higher": True, "step": 0.05, "fmt": "{:.2f}", "field": "vision_min"},
    "wards_placed_10": {"label": "Wards placed per 10 min", "higher": True, "step": 0.1, "fmt": "{:.1f}",
                        "field": "wards_placed_10"},
    "kp": {"label": "Kill participation", "higher": True, "step": 0.01, "fmt": "{:.0%}", "field": "kp"},
}
SUPPORT_LEAVES_OUT = ("cs10", "cs_min", "gold_min")


def role_stats(role):
    """The stats a goal can be set on for this role, in the order they are offered."""
    return [k for k in STATS if not (role == "UTILITY" and k in SUPPORT_LEAVES_OUT)]


def op(stat):
    return ">=" if STATS[stat]["higher"] else "<="


def fmt(stat, value):
    return STATS[stat]["fmt"].format(value)


def fmt_avg(stat, value):
    return STATS[stat].get("avg", STATS[stat]["fmt"]).format(value)


def goal_text(goal):
    """'CS at 10 min >= 70'."""
    return f"{STATS[goal['stat']]['label']} {op(goal['stat'])} {fmt(goal['stat'], goal['target'])}"


# ---- the file -----------------------------------------------------------------
def goals_path(data_dir):
    return Path(data_dir) / "goals.json"


def load_goals(path):
    """{player: {"Champion|ROLE": [{"stat", "target"}]}}; {} when there is no file yet or it cannot be read."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_goals(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def pair_key(champion, role):
    return f"{champion}|{role}"


def get_goals(data, player, champion, role):
    return [g for g in data.get(player, {}).get(pair_key(champion, role), []) if g.get("stat") in STATS]


def add_goal(data, player, champion, role, stat, target):
    """Set a goal on `stat` (one goal per stat: a second one replaces the first). ValueError for a stat the role
    has no goals on, or a fourth goal."""
    if stat not in role_stats(role):
        raise ValueError(f"No goals on {STATS.get(stat, {}).get('label', stat)} for {role}.")
    goals = [g for g in get_goals(data, player, champion, role) if g["stat"] != stat]
    if len(goals) >= MAX_GOALS:
        raise ValueError(f"At most {MAX_GOALS} goals for {champion} {role}: remove one first.")
    goals.append({"stat": stat, "target": float(target)})
    data.setdefault(player, {})[pair_key(champion, role)] = goals
    return data


def remove_goal(data, player, champion, role, stat):
    goals = [g for g in get_goals(data, player, champion, role) if g["stat"] != stat]
    if goals:
        data.setdefault(player, {})[pair_key(champion, role)] = goals
    else:
        data.get(player, {}).pop(pair_key(champion, role), None)
        if player in data and not data[player]:
            del data[player]
    return data


# ---- the games ----------------------------------------------------------------
def pairs(rows):
    """[(champion, role, games)] the player has games on, most played first; remakes left out."""
    counts = {}
    for r in rows:
        if not r.get("remake"):
            counts[(r["champion"], r["role"])] = counts.get((r["champion"], r["role"]), 0) + 1
    return [(c, r, n) for (c, r), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def last_games(rows, champion, role, n=LAST):
    """The newest n games on this champion and role, newest first; remakes left out."""
    games = [r for r in rows if not r.get("remake") and r["champion"] == champion and r["role"] == role]
    return sorted(games, key=lambda r: r["created"], reverse=True)[:n]


def value(row, stat, folder):
    """The stat in one game, or None: CS at 10 minutes needs a saved timeline and a game of 10 minutes or more."""
    field = STATS[stat]["field"]
    if field:
        return row.get(field)
    key = (str(folder), row["match_id"], row["puuid"])
    if key not in _CS10:  # a saved timeline never changes; one not saved yet is looked for again next time
        tl = timelines.load_timeline(folder, row["match_id"])
        if tl is None:
            return None
        curve = timelines.stat_by_minute(tl, row["puuid"], "cs")
        _CS10[key] = curve[CS_MINUTE] if len(curve) > CS_MINUTE else None
    return _CS10[key]


_CS10 = {}  # (timelines folder, match id, puuid) -> CS at 10 minutes, read once per run


def hit(stat, v, target):
    return v >= target if STATS[stat]["higher"] else v <= target


def mean(rows, stat, folder):
    """(average over the games that have the stat, how many have it); (None, 0) when none does."""
    vals = [v for v in (value(r, stat, folder) for r in rows) if v is not None]
    return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)


def progress(goal, games, folder):
    """How the games (newest first) did on one goal: a mark per game (True hit, False missed, None no data)."""
    marks = []
    for r in games:
        v = value(r, goal["stat"], folder)
        marks.append(None if v is None else hit(goal["stat"], v, goal["target"]))
    counted = [m for m in marks if m is not None]
    return {"goal": goal, "text": goal_text(goal), "marks": marks, "hits": sum(counted), "counted": len(counted),
            "average": mean(games, goal["stat"], folder)[0]}


def progress_line(p):
    """'CS at 10 min >= 70: hit in 4 of the last 10 games.'"""
    if not p["counted"]:
        return f"{p['text']}: no game here has it yet."
    games = len(p["marks"])
    line = f"{p['text']}: hit in {p['hits']} of the last {games} game{'' if games == 1 else 's'}"
    if p["counted"] < games:
        line += f" ({games - p['counted']} without the data)"
    return line + "."


def round_toward(stat, x, toward_higher):
    """x rounded to the stat's step, on the side of high rank, so the target is at least halfway there."""
    step = STATS[stat]["step"]
    q = x / step
    q = math.ceil(q - 1e-9) if toward_higher else math.floor(q + 1e-9)
    return round(q * step, 4)


def suggest(games, base_rows, role, folder, skip=()):
    """The starting target for the biggest current gap: of the role's stats (but those in `skip`), the one where
    the player's average over `games` is furthest behind the high-rank average, as a share of the high-rank value;
    the target is halfway between the two, rounded toward high rank. None when there is nothing behind."""
    best = None
    for stat in role_stats(role):
        if stat in skip:
            continue
        mine, n = mean(games, stat, folder)
        high, hn = mean(base_rows, stat, folder)
        if mine is None or not high:
            continue
        higher = STATS[stat]["higher"]
        gap = (high - mine) / high if higher else (mine - high) / high
        if gap <= 0 or (best and gap <= best["gap"]):
            continue
        target = round_toward(stat, (mine + high) / 2, toward_higher=higher)
        best = {"stat": stat, "target": target, "mine": mine, "high": high, "gap": gap, "games": n, "high_games": hn}
    return best


def suggest_line(s, champion, role):
    if s is None:
        return f"You are at or above high rank on every goal stat for {champion} {role}: no target to suggest."
    stat, label = s["stat"], STATS[s["stat"]]["label"]
    return (f"Biggest gap: {label}. You average {fmt_avg(stat, s['mine'])} over your last {s['games']} "
            f"game{'' if s['games'] == 1 else 's'}; high-rank {champion} {role} players average {fmt_avg(stat, s['high'])} "
            f"({s['high_games']} games). Suggested starting goal, halfway there: {label} {op(stat)} {fmt(stat, s['target'])}.")


def view(rows, base_rows, data, player, champion, role, folder):
    """Everything the Goals view shows for one champion and role."""
    games = last_games(rows, champion, role)
    goals = get_goals(data, player, champion, role)
    s = suggest(games, base_rows, role, folder, skip={g["stat"] for g in goals})
    return {"champion": champion, "role": role, "games": games, "goals": goals,
            "progress": [progress(g, games, folder) for g in goals], "suggestion": s,
            "suggestion_line": suggest_line(s, champion, role), "room": len(goals) < MAX_GOALS}


def caption(name, v):
    n = len(v["games"])
    if not n:
        return f"{name}: no saved games on {v['champion']} {v['role']}."
    return (f"{name}: your last {n} game{'' if n == 1 else 's'} on {v['champion']} {v['role']}, newest first "
            f"(at most {LAST}). Remakes left out. Up to {MAX_GOALS} goals per champion and role.")


def marks_text(marks):
    """One sign per game, newest first: a check for a hit, a cross for a miss, a dash for no data."""
    return " ".join("\u2713" if m else "\u2717" if m is False else "-" for m in marks)
