"""Per-game and per-champion summary of saved Match-V5 JSON for one player (by puuid)."""
import json
from pathlib import Path


def game_row(match, puuid):
    """One player's line for one match, or None when the player is not in it."""
    info = match["info"]
    me = next((p for p in info["participants"] if p["puuid"] == puuid), None)
    if me is None:
        return None
    minutes = max(info["gameDuration"], 1) / 60  # Match-V5 gameDuration is seconds
    team_dmg = sum(p["totalDamageDealtToChampions"] for p in info["participants"] if p["teamId"] == me["teamId"])
    k, d, a = me["kills"], me["deaths"], me["assists"]
    return {
        "match_id": match["metadata"]["matchId"],
        "created": info.get("gameCreation", 0),
        "champion": me["championName"],
        "role": me.get("teamPosition") or me.get("individualPosition") or "-",
        "win": me["win"],
        "k": k, "d": d, "a": a,
        "kda": (k + a) / max(d, 1),
        "cs_min": (me["totalMinionsKilled"] + me["neutralMinionsKilled"]) / minutes,
        "gold_min": me["goldEarned"] / minutes,
        "vision": me["visionScore"],
        "dmg_share": me["totalDamageDealtToChampions"] / team_dmg if team_dmg else 0.0,
    }


def summarize(matches, puuid):
    rows = sorted(filter(None, (game_row(m, puuid) for m in matches)), key=lambda r: r["created"], reverse=True)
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
