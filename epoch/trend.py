"""The Trend view: a rolling average over the player's saved games, game by game, with the high-rank average as
a flat reference line, so it shows whether a gap is closing. Used by the desktop window and the page."""
from collections import Counter

from .compare import average

WINDOW = 5  # each point is the average of that game and the games before it, at most this many

# key, label, higher_is_better (the keys are the ones compare.average gives)
STATS = [
    ("cs_min", "CS per minute", True),
    ("deaths", "Deaths per game", False),
    ("kda", "KDA", True),
    ("vision_min", "Vision score per minute", True),
    ("gold_min", "Gold per minute", True),
]
FMT = {"cs_min": "{:.1f}", "deaths": "{:.1f}", "kda": "{:.2f}", "vision_min": "{:.2f}", "gold_min": "{:.0f}"}
STEADY = 0.02  # a gap that moved by less than this share of the high-rank value counts as "about the same"


def options(rows):
    """(champions, roles) the player has games on, each as [(name, games)], most played first."""
    rows = [r for r in rows if not r.get("remake")]
    order = lambda counts: sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return order(Counter(r["champion"] for r in rows)), order(Counter(r["role"] for r in rows))


def pick(rows, champion=None, role=None):
    """The player's games for this champion and role (None = all), oldest first, remakes left out."""
    return sorted((r for r in rows if not r.get("remake")
                   and champion in (None, r["champion"]) and role in (None, r["role"])), key=lambda r: r["created"])


def rolling(games, window=WINDOW):
    """{stat: [value per game]}: at each game (oldest first) the average of that game and the ones before it,
    `window` games at most. The first window-1 points average the fewer games there are so far."""
    out = {key: [] for key, _, _ in STATS}
    for i in range(len(games)):
        avg = average(games[max(0, i - window + 1):i + 1])
        for key in out:
            out[key].append(avg[key])
    return out


def reference(games, base_for):
    """The flat high-rank line: ({stat: value} or None, high-rank games behind it, [(champion, role)] without any).

    base_for(champion, role) gives the high-rank rows for that pair. On one champion and role the line is that
    baseline's average, the number the stat table shows. Over a mix it is the average of the baselines weighted
    by how many of these games were on each champion and role; a pair with no high-rank games is left out."""
    pairs = Counter((r["champion"], r["role"]) for r in games)
    avgs, missing, high_n = {}, [], 0
    for pair in pairs:
        avg = average(base_for(*pair))
        if avg:
            avgs[pair] = avg
            high_n += avg["games"]
        else:
            missing.append(pair)
    used = sum(pairs[p] for p in avgs)
    if not used:
        return None, 0, sorted(missing)
    return {key: sum(avgs[p][key] * pairs[p] for p in avgs) / used for key, _, _ in STATS}, high_n, sorted(missing)


def behind(key, value, ref):
    """How far `value` is behind the high-rank value, in the stat's own unit (0 or less = level or better)."""
    higher = next(h for k, _, h in STATS if k == key)
    return ref - value if higher else value - ref


def sentence(key, points, ref, ref_then=None, mixed=False, window=WINDOW):
    """One line per stat: where the player is now, the high-rank value, and whether the gap is closing.
    The gap after the first `window` games is compared with the gap now, so it takes window + 1 games.

    `ref` is the high-rank value for the last `window` games and `ref_then` the one for the first `window`
    (default: the same). On one champion and role both are the flat line. Over a mix (`mixed`) each is the high
    rank on those games' own champions and roles, so that playing other champions does not read as a gap moving."""
    label = next(l for k, l, _ in STATS if k == key)
    if not points:
        return f"{label}: no games."
    f = FMT[key].format
    n = min(len(points), window)
    out = f"{label}: {f(points[-1])} over your last {n} game{'' if n == 1 else 's'}"
    if ref is None:
        return out + f". No high-rank games saved for {'these games' if mixed else 'this pick'}."
    out += f"; high rank {'on the champions and roles of those games ' if mixed else ''}{f(ref)}. "
    now = behind(key, points[-1], ref)
    if len(points) <= window:
        return out + f"Fewer than {window + 1} games: too few to say whether the gap is closing."
    ref_then = ref if ref_then is None and not mixed else ref_then
    if ref_then is None:
        return out + f"No high-rank games saved for your first {window} games here, so there is no earlier gap to compare."
    then = behind(key, points[window - 1], ref_then)
    if now <= 0:
        return out + "You are at or better than high rank now."
    if then <= 0:
        return out + f"You were at or better than high rank after your first {window} games here and are {f(now)} behind now: widening."
    move = ("about the same" if abs(now - then) < STEADY * abs(ref) else "closing" if now < then else "widening")
    return out + f"The gap was {f(then)} after your first {window} games here and is {f(now)} now: {move}."


def trend(rows, base_for, champion=None, role=None, window=WINDOW):
    """Everything the Trend view draws for one pick of champion and role (None = all)."""
    games = pick(rows, champion, role)
    series = rolling(games, window)
    ref, high_n, missing = reference(games, base_for) if games else (None, 0, [])
    mixed = len({(r["champion"], r["role"]) for r in games}) > 1
    # the sentences measure each end against high rank on that end's own games; on one champion and role that is `ref`
    ref_now, ref_then = (reference(part, base_for)[0] if mixed else ref for part in (games[-window:], games[:window]))
    return {"champion": champion, "role": role, "window": window, "games": games, "mixed": mixed,
            "x": list(range(1, len(games) + 1)), "series": series, "ref": ref, "high_n": high_n, "missing": missing,
            "sentences": {key: sentence(key, series[key], ref_now and ref_now[key], ref_then and ref_then[key],
                                        mixed, window) for key, _, _ in STATS}}


def caption(name, t):
    """The line above the charts: whose games, how many, which pick, and what the two lines are."""
    n = len(t["games"])
    where = f"{t['champion'] or 'all champions'}, {t['role'] or 'all roles'}"
    if not n:
        return f"{name}: no saved games on {where}."
    return (f"{name}: {n} saved game{'' if n == 1 else 's'} on {where}, oldest to newest. Each point is the average "
            f"of that game and the games before it, {t['window']} at most. Remakes left out. The flat line is the "
            f"high-rank average on the same champions and roles."
            + (" These games are on more than one champion or role, so the line also moves with what was played: "
               "each sentence measures the gap against high rank on those games' own champions and roles, "
               "not against the flat line." if t["mixed"] else ""))


def missing_note(t):
    """Which of the picked games have no high-rank games behind them, or '' when every one has."""
    if not t["missing"]:
        return ""
    pairs = ", ".join(f"{c} {r}" for c, r in t["missing"])
    if t["ref"] is None:
        return f"No high-rank games saved yet for {pairs}: there is no high-rank line."
    return f"No high-rank games saved yet for {pairs}: the high-rank line leaves them out."
