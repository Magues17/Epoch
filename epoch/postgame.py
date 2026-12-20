"""The after-game card: a few plain lines about the newest game, shown at the top of the desktop window and the page.

The result, the two stats furthest below high rank in that game, the one stat furthest above it, and one concrete
thing to try next game. Everything comes from rules on the numbers (compare.compare on that one game against the
high-rank games on the same champion and role); no AI call. Post-game only: it reads saved games.
"""
import math

from .matches import game_date, game_length, game_lines

# key -> (step a target is rounded to, its format, the advice for next game). The target is halfway between this
# game and high rank, rounded toward high rank, as Goals does; {t} is the target, {total} the target over the
# length of this game (a count), {m} and {b} this game and high rank.
TIPS = {
    "cs_min": (0.1, "{:.1f}", "Farm {t} CS a minute: about {cs10} CS at 10 minutes. Last-hit every wave between "
                              "fights and take the side wave on your way back from a back."),
    "gold_min": (5, "{:.0f}", "Earn {t} gold a minute ({total} gold over a game this long). When your lane is pushed, "
                              "take plates or the next wave instead of waiting in the river."),
    "xp_min": (5, "{:.0f}", "Gain {t} XP a minute. Stand in range of every wave that dies, and do not leave lane "
                            "while a wave is about to crash into your tower."),
    "deaths": (1, "{:.0f}", "Die at most {t} times (this game: {m}). Before you walk into fog, check where the "
                            "enemy jungler was last seen; if you do not know, wait for a ward."),
    "kda": (0.1, "{:.1f}", "Aim for a KDA of {t}: back off when you are under half health and the enemy has more "
                           "people nearby than you do."),
    "assists": (1, "{:.0f}", "Get {t} assists: after you push your wave, walk to the next fight or objective with "
                             "your jungler."),
    "vision_min": (0.05, "{:.2f}", "Get {t} vision score a minute (about {total} over a game this long). Buy a "
                                   "control ward every time you back and use your trinket when it is ready."),
    "wards_placed_10": (0.1, "{:.1f}", "Place {t} wards every 10 minutes ({total} over a game this long): your "
                                       "trinket each time it is ready, and a control ward every back."),
    "wards_killed_10": (0.1, "{:.1f}", "Clear {t} enemy wards every 10 minutes ({total} over a game this long). "
                                       "Sweep the river and the jungle entrances before dragon and baron."),
    "dmg_share": (0.01, "{:.0%}", "Deal {t} of your team's damage to champions: join the fights your team takes, "
                                  "and use your whole combo on the nearest enemy you can reach safely."),
    "kp": (0.01, "{:.0%}", "Be in on {t} of your team's kills: when your wave is pushed, move toward the next "
                           "fight or dragon instead of farming alone."),
}


def round_toward(key, x, toward_higher):
    """x rounded to the stat's step on the side of high rank, so the target is at least halfway there."""
    step = TIPS[key][0]
    q = x / step
    q = math.ceil(q - 1e-9) if toward_higher else math.floor(q + 1e-9)
    return round(q * step, 4)


def tip(line, minutes):
    """One concrete thing to try next game, for the stat line furthest below high rank."""
    key = line["key"]
    if key not in TIPS:
        return f"Work on {line['label'].lower()}: it was the furthest below high rank this game."
    _, fmt, text = TIPS[key]
    higher = key != "deaths"
    t = round_toward(key, (line["you"] + line["high_rank"]) / 2, toward_higher=higher)
    per = {"gold_min": minutes, "vision_min": minutes, "wards_placed_10": minutes / 10, "wards_killed_10": minutes / 10}
    return "Next game: " + text.format(
        t=fmt.format(t), m=fmt.format(line["you"]), b=fmt.format(line["high_rank"]),
        total=f"{t * per.get(key, 1):.0f}", cs10=f"{t * 10:.0f}")


def stat_text(line):
    """'CS per minute 5.2 vs 7.4 high rank (30% below)'."""
    fmt = TIPS.get(line["key"], (None, "{:.2f}"))[1]
    word = "below" if line["gap"] < 0 else "above"
    return (f"{line['label']} {fmt.format(line['you'])} vs {fmt.format(line['high_rank'])} high rank "
            f"({abs(line['gap']):.0%} {word})")


def card(rows, base_for):
    """The card for the newest game in `rows` (summary rows, newest first, remakes already out). base_for(champion,
    role) gives the high-rank rows for that champion and role. A dict with the game row, the result line, the two
    lines furthest below, the line furthest above, the tip and the plain text; None when there is no game."""
    if not rows:
        return None
    row = rows[0]
    base_rows = base_for(row["champion"], row["role"])
    result = (f"{'Win' if row['win'] else 'Loss'} on {row['champion']} {row['role']}, {row['k']}/{row['d']}/{row['a']}, "
              f"{game_length(row.get('duration'))} ({game_date(row['created'])})")
    out = {"row": row, "result": result, "below": [], "above": None, "tip": None, "high_games": len(base_rows)}
    lines = game_lines(row, base_rows)
    if lines is None:
        out["text"] = [f"Last game: {result}.",
                       f"No high-rank games saved yet for {row['champion']} {row['role']}, so nothing to compare."]
        return out
    below = sorted((l for l in lines if l["gap"] < 0), key=lambda l: l["gap"])
    above = sorted((l for l in lines if l["gap"] > 0), key=lambda l: -l["gap"])
    out["below"], out["above"] = below[:2], (above[0] if above else None)
    minutes = max(row.get("duration") or 0, 60) / 60
    out["tip"] = tip(below[0], minutes) if below else "Next game: the same plan. Every stat was at or above high rank."
    text = [f"Last game: {result}."]
    text.append("Furthest below high rank: " + ("; ".join(stat_text(l) for l in out["below"]) if out["below"] else
                                                 "none, every stat was at or above high rank") + ".")
    text.append("Beat high rank: " + (stat_text(out["above"]) if out["above"] else "no stat this game") + ".")
    text.append(out["tip"])
    note = f"Compared with {len(base_rows)} high-rank game{'' if len(base_rows) == 1 else 's'} on the same champion and role."
    if len(base_rows) < 10:
        note += " Low confidence: fewer than 10."
    text.append(note)
    out["text"] = text
    return out
