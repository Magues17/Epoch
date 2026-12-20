"""Your averages next to the high-rank baseline on the same champion and role, and the biggest gaps."""
from collections import Counter

# key, label, higher_is_better
STATS = [
    ("kda", "KDA", True),
    ("deaths", "Deaths per game", False),
    ("cs_min", "CS per minute", True),
    ("gold_min", "Gold per minute", True),
    ("vision_min", "Vision score per minute", True),
    ("dmg_share", "Damage share", True),
    ("kp", "Kill participation", True),
    ("win_rate", "Win rate", True),
]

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
    "vision_min": "Your vision score is {m:.2f} a minute; high-rank {c} players get {b:.2f}.",
    "dmg_share": "You deal {m:.0%} of your team's damage to champions; high-rank {c} players deal {b:.0%}.",
    "kp": "You are in on {m:.0%} of your team's kills; high-rank {c} players are in on {b:.0%}.",
    "win_rate": "You win {m:.0%} of your games; high-rank {c} players win {b:.0%}.",
}


def average(rows):
    """Averages over game rows (from summary.game_row). Remakes are left out. None when no games."""
    rows = [r for r in rows if not r.get("remake")]
    n = len(rows)
    if not n:
        return None
    mean = lambda f: sum(r[f] for r in rows) / n
    return {
        "games": n,
        "kda": sum(r["k"] + r["a"] for r in rows) / max(sum(r["d"] for r in rows), 1),
        "deaths": mean("d"),
        "cs_min": mean("cs_min"),
        "gold_min": mean("gold_min"),
        "vision_min": mean("vision_min"),
        "dmg_share": mean("dmg_share"),
        "kp": mean("kp"),
        "win_rate": mean("win"),
    }


def main_role(rows, champion):
    roles = Counter(r["role"] for r in rows if r["champion"] == champion and not r.get("remake"))
    return roles.most_common(1)[0][0] if roles else None


def compare(mine, base):
    """One line per stat: you, high rank, and how far you are from them (+ better, - worse, as a fraction)."""
    out = []
    for key, label, higher in STATS:
        m, b = mine[key], base[key]
        if b:
            gap = (m - b) / b if higher else (b - m) / b
        else:
            gap = 0.0 if m == b else (1.0 if (m > b) == higher else -1.0)
        out.append({"key": key, "label": label, "you": m, "high_rank": b, "gap": gap})
    return out


def biggest_gaps(lines, n=3):
    """The n stats where you are furthest below the baseline; only stats where you are below."""
    return sorted((l for l in lines if l["gap"] < 0), key=lambda l: l["gap"])[:n]


def gap_sentence(line, champion):
    s = SENTENCES[line["key"]].format(m=line["you"], b=line["high_rank"], c=champion)
    return f"{line['label']}: {s} That is {abs(line['gap']):.0%} worse."
