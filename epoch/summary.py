"""Per-game and per-champion summary of saved Match-V5 JSON for one player (by puuid)."""
import json
from pathlib import Path

REMAKE_SECONDS = 300  # games under 5 minutes are remakes and stay out of every average


def is_remake(match):
    info = match["info"]
    return info["gameDuration"] < REMAKE_SECONDS or any(p.get("gameEndedInEarlySurrender") for p in info["participants"])


def game_row(match, puuid):
    """One player's line for one match, or None when the player is not in it."""
    info = match["info"]
    me = next((p for p in info["participants"] if p["puuid"] == puuid), None)
    if me is None:
        return None
    minutes = max(info["gameDuration"], 1) / 60  # Match-V5 gameDuration is seconds
    team = [p for p in info["participants"] if p["teamId"] == me["teamId"]]
    team_dmg = sum(p["totalDamageDealtToChampions"] for p in team)
    team_kills = sum(p["kills"] for p in team)
    k, d, a = me["kills"], me["deaths"], me["assists"]
    return {
        "match_id": match["metadata"]["matchId"],
        "puuid": puuid,
        "created": info.get("gameCreation", 0),
        "duration": info["gameDuration"],
        "champion": me["championName"],
        "role": me.get("teamPosition") or me.get("individualPosition") or "-",
        "win": me["win"],
        "k": k, "d": d, "a": a,
        "kda": (k + a) / max(d, 1),
        "cs_min": (me["totalMinionsKilled"] + me["neutralMinionsKilled"]) / minutes,
        "gold_min": me["goldEarned"] / minutes,
        "xp_min": me["champExperience"] / minutes if "champExperience" in me else None,
        "wards_placed_10": me["wardsPlaced"] / minutes * 10 if "wardsPlaced" in me else None,
        "wards_killed_10": me["wardsKilled"] / minutes * 10 if "wardsKilled" in me else None,
        "vision": me["visionScore"],
        "vision_min": me["visionScore"] / minutes,
        "dmg_share": me["totalDamageDealtToChampions"] / team_dmg if team_dmg else 0.0,
        "kp": (k + a) / team_kills if team_kills else 0.0,
        "remake": is_remake(match),
    }


def summarize(matches, puuid):
    rows = sorted((r for r in (game_row(m, puuid) for m in matches) if r and not r["remake"]), key=lambda r: r["created"], reverse=True)
    champs = {}
    for r in rows:
        champs.setdefault(r["champion"], []).append(r)
    avgs = []
    for champ, rs in champs.items():
        n = len(rs)
        avgs.append({
            "champion": champ, "games": n,
            "win_rate": sum(r["win"] for r in rs) / n,
            "kda": sum(r["k"] + r["a"] for r in rs) / max(sum(r["d"] for r in rs), 1),
            **{f: sum(r[f] for r in rs) / n for f in ("cs_min", "gold_min", "vision", "dmg_share")},
        })
    avgs.sort(key=lambda c: (-c["games"], c["champion"]))
    return rows, avgs


def format_summary(rows, avgs):
    out = [f"{'match':<16} {'champion':<13} {'role':<8} {'W/L':<3} {'K/D/A':<9} {'KDA':>5} {'CS/m':>5} {'G/m':>5} {'vis':>4} {'dmg%':>5}"]
    for r in rows:
        kda = f"{r['k']}/{r['d']}/{r['a']}"
        out.append(f"{r['match_id']:<16} {r['champion']:<13} {r['role']:<8} {'W' if r['win'] else 'L':<3} "
                   f"{kda:<9} {r['kda']:>5.2f} "
                   f"{r['cs_min']:>5.1f} {r['gold_min']:>5.0f} {r['vision']:>4} {r['dmg_share']:>5.0%}")
    out += ["", "Averages per champion",
            f"{'champion':<13} {'games':>5} {'win%':>5} {'KDA':>5} {'CS/m':>5} {'G/m':>5} {'vis':>5} {'dmg%':>5}"]
    for c in avgs:
        out.append(f"{c['champion']:<13} {c['games']:>5} {c['win_rate']:>5.0%} {c['kda']:>5.2f} {c['cs_min']:>5.1f} "
                   f"{c['gold_min']:>5.0f} {c['vision']:>5.1f} {c['dmg_share']:>5.0%}")
    return "\n".join(out)


def load_saved(data_dir):
    data_dir = Path(data_dir)
    account = json.loads((data_dir / "account.json").read_text(encoding="utf-8"))
    matches = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((data_dir / "matches").glob("*.json"))]
    return account, matches
