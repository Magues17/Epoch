"""The Matches list: one line per recent game, and one game's stats next to the high-rank baseline for its
champion and role (the compare code, fed one game). Used by the desktop window and the page."""
from datetime import datetime

from .compare import average, compare, MIN_GAMES

# A single game has no win rate to compare (it is a win or a loss, shown in the list), so that line is left out.
GAME_SKIP = {"win_rate"}


def game_length(seconds):
    """Match-V5 gameDuration (seconds) as 'm:ss'."""
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def game_date(created_ms):
    """gameCreation (milliseconds since 1970) as the local date and time, 'YYYY-MM-DD HH:MM'."""
    return datetime.fromtimestamp((created_ms or 0) / 1000).strftime("%Y-%m-%d %H:%M") if created_ms else "-"


def match_list(rows):
    """One display line per game row (summary.game_row; newest first, as summarize gives them)."""
    return [{
        "Date": game_date(r["created"]),
        "Champion": r["champion"],
        "Role": r["role"],
        "Result": "Win" if r["win"] else "Loss",
        "KDA": f"{r['k']}/{r['d']}/{r['a']} ({r['kda']:.2f})",
        "CS/min": f"{r['cs_min']:.1f}",
        "Length": game_length(r.get("duration")),
    } for r in rows]


def game_title(row):
    """'2026-12-18 21:04, Malzahar MIDDLE, Win, 7/2/9'."""
    return (f"{game_date(row['created'])}, {row['champion']} {row['role']}, {'Win' if row['win'] else 'Loss'}, "
            f"{row['k']}/{row['d']}/{row['a']}")


def game_lines(row, base_rows):
    """This one game against the average of the high-rank rows (compare.compare, the stat set of the game's
    role), without win rate.
    None when there is no high-rank game for this champion and role."""
    mine, high = average([row]), average(base_rows)
    if not mine or not high:
        return None
    return [l for l in compare(mine, high, row["role"]) if l["key"] not in GAME_SKIP]


def game_sample_line(high_n, minimum=MIN_GAMES):
    """The sample line under one game's comparison: the game is one game, so only the high-rank side can be short."""
    line = f"this game vs {high_n} high-rank game{'' if high_n == 1 else 's'}"
    if high_n < minimum:
        line += f". Low confidence: fewer than {minimum} games on the high-rank side."
    return line
