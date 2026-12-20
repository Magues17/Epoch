"""Your averages next to the high-rank baseline on the same champion and role, and the biggest gaps."""
from collections import Counter

# key, label, higher_is_better: every stat there is; a role set (below) picks which ones are shown, in what order
STATS = [
    ("kda", "KDA", True),
    ("deaths", "Deaths per game", False),
    ("assists", "Assists per game", True),
    ("cs_min", "CS per minute", True),
    ("gold_min", "Gold per minute", True),
    ("xp_min", "XP per minute", True),
    ("vision_min", "Vision score per minute", True),
    ("wards_placed_10", "Wards placed per 10 minutes", True),
    ("wards_killed_10", "Wards cleared per 10 minutes", True),
    ("dmg_share", "Damage share", True),
    ("kp", "Kill participation", True),
    ("win_rate", "Win rate", True),
]

# The stat set depends on the role. "key" stats come first in the table and count KEY_WEIGHT times in Biggest
# gaps; "rest" follows. A support (UTILITY) is not measured on CS, gold or XP at all.
ROLE_SETS = {
    "support": {"name": "Support",
                "first": "vision, wards placed and cleared, kill participation, assists and deaths",
                "key": ["vision_min", "wards_placed_10", "wards_killed_10", "kp", "assists", "deaths"],
                "rest": ["kda", "win_rate"]},
    "laner": {"name": "Laner and jungle",
              "first": "CS, gold and XP",
              "key": ["cs_min", "gold_min", "xp_min"],
              "rest": ["kda", "deaths", "vision_min", "dmg_share", "kp", "win_rate"]},
}
KEY_WEIGHT = 2  # in Biggest gaps a gap on one of the role's key stats counts double
# Stats that rows saved before they were kept do not have; such a stat is averaged over the rows that have it.
OPTIONAL = ("xp_min", "wards_placed_10", "wards_killed_10")

MIN_GAMES = 10  # a comparison with fewer games than this on either side is flagged low confidence


def low_confidence(mine_n, high_n, minimum=MIN_GAMES):
    return mine_n < minimum or high_n < minimum


def sample_line(mine_n, high_n, minimum=MIN_GAMES):
    """'you: N games, high rank: M games', and the low-confidence flag when either side is under `minimum`."""
    games = lambda n: f"{n} game{'' if n == 1 else 's'}"
    line = f"you: {games(mine_n)}, high rank: {games(high_n)}"
    if low_confidence(mine_n, high_n, minimum):
        side = ("both sides" if max(mine_n, high_n) < minimum else
                "your side" if mine_n < minimum else "the high-rank side")
        line += f". Low confidence: fewer than {minimum} games on {side}."
    return line


SENTENCES = {
    "kda": "Your KDA is {m:.2f}; high-rank {c} players get {b:.2f}.",
    "deaths": "You die {m:.1f} times a game; high-rank {c} players die {b:.1f} times.",
    "cs_min": "You farm {m:.1f} CS a minute; high-rank {c} players farm {b:.1f}.",
    "gold_min": "You earn {m:.0f} gold a minute; high-rank {c} players earn {b:.0f}.",
    "xp_min": "You gain {m:.0f} XP a minute; high-rank {c} players gain {b:.0f}.",
    "assists": "You get {m:.1f} assists a game; high-rank {c} players get {b:.1f}.",
    "wards_placed_10": "You place {m:.1f} wards every 10 minutes; high-rank {c} players place {b:.1f}.",
    "wards_killed_10": "You clear {m:.1f} enemy wards every 10 minutes; high-rank {c} players clear {b:.1f}.",
    "vision_min": "Your vision score is {m:.2f} a minute; high-rank {c} players get {b:.2f}.",
    "dmg_share": "You deal {m:.0%} of your team's damage to champions; high-rank {c} players deal {b:.0%}.",
    "kp": "You are in on {m:.0%} of your team's kills; high-rank {c} players are in on {b:.0%}.",
    "win_rate": "You win {m:.0%} of your games; high-rank {c} players win {b:.0%}.",
}


def role_set(role):
    """The stat set for a Match-V5 team position: Support for UTILITY, Laner and jungle for every other role."""
    return ROLE_SETS["support" if role == "UTILITY" else "laner"]


def average(rows):
    """Averages over game rows (from summary.game_row). Remakes are left out. None when no games.
    XP and ward stats are averaged over the rows that have them (rows saved before they were kept do not): None
    when no row has one, and "partial" says how many rows a stat is from when that is not all of them."""
    rows = [r for r in rows if not r.get("remake")]
    n = len(rows)
    if not n:
        return None
    mean = lambda f: sum(r[f] for r in rows) / n
    out = {
        "games": n,
        "kda": sum(r["k"] + r["a"] for r in rows) / max(sum(r["d"] for r in rows), 1),
        "deaths": mean("d"),
        "assists": mean("a"),
        "cs_min": mean("cs_min"),
        "gold_min": mean("gold_min"),
        "vision_min": mean("vision_min"),
        "dmg_share": mean("dmg_share"),
        "kp": mean("kp"),
        "win_rate": mean("win"),
        "partial": {},
    }
    for key in OPTIONAL:
        have = [r[key] for r in rows if r.get(key) is not None]
        out[key] = sum(have) / len(have) if have else None
        if len(have) < n:
            out["partial"][key] = len(have)
    return out


def main_role(rows, champion):
    roles = Counter(r["role"] for r in rows if r["champion"] == champion and not r.get("remake"))
    return roles.most_common(1)[0][0] if roles else None


def compare(mine, base, role=None):
    """One line per stat of the role's set, key stats first: you, high rank, and how far you are from them
    (+ better, - worse, as a fraction). A stat one side has no number for is left out."""
    chosen = role_set(role)
    info = {key: (label, higher) for key, label, higher in STATS}
    out = []
    for key in chosen["key"] + chosen["rest"]:
        label, higher = info[key]
        m, b = mine.get(key), base.get(key)
        if m is None or b is None:
            continue
        if b:
            gap = (m - b) / b if higher else (b - m) / b
        else:
            gap = 0.0 if m == b else (1.0 if (m > b) == higher else -1.0)
        out.append({"key": key, "label": label, "you": m, "high_rank": b, "gap": gap, "key_stat": key in chosen["key"]})
    return out


def biggest_gaps(lines, n=3):
    """The n stats where you are furthest below the baseline; only stats where you are below. A gap on one of the
    role's key stats counts KEY_WEIGHT times, so a support's list leads with vision and wards and a laner's with
    CS, gold and XP unless another gap is more than twice as large."""
    weighted = lambda l: l["gap"] * (KEY_WEIGHT if l.get("key_stat") else 1)
    return sorted((l for l in lines if l["gap"] < 0), key=weighted)[:n]


def stat_set_line(role, high=None):
    """Which role set is in use, that the high-rank games are in the same role, and (when the high-rank average
    `high` is given) which of the set's stats the saved high-rank games do not all have."""
    chosen = role_set(role)
    line = (f"Stat set: {chosen['name']} ({chosen['first']} first). "
            f"Compared only with high-rank games in the same role ({role}).")
    labels = {key: label for key, label, _ in STATS}
    for key in chosen["key"] + chosen["rest"]:
        got = (high or {}).get("partial", {}).get(key)
        if got is not None:
            line += (f" {labels[key]} is left out: no saved high-rank game has it." if not got else
                     f" {labels[key]} is from {got} of the {high['games']} high-rank games.")
    return line


def gap_sentence(line, champion):
    s = SENTENCES[line["key"]].format(m=line["you"], b=line["high_rank"], c=champion)
    return f"{line['label']}: {s} That is {abs(line['gap']):.0%} worse."
