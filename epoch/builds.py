"""The Build view: for one champion and role, the player's most common first three completed items and the minute he
finished each, and his usual skill max order, against high rank on the same champion and role. Read from the
ITEM_PURCHASED, ITEM_UNDO and SKILL_LEVEL_UP events of saved Match-V5 timelines; nothing is asked of Riot here.

Item names, and which items count as completed, come from Riot's Data Dragon item.json, fetched once and kept as
data/ddragon/item.json (gitignored). Data Dragon is public and needs no key.
"""
import json
import math
import urllib.request
from collections import Counter
from pathlib import Path

from .timelines import MINUTE_MS, participant_id

DDRAGON = "https://ddragon.leagueoflegends.com"
SLOTS = 3  # first three completed items
SKILLS = {1: "Q", 2: "W", 3: "E"}  # skillSlot 4 is R, which is not part of the max order
ORDINAL = ["1st", "2nd", "3rd"]
SAME_TIME = 0.5  # minutes; a gap in finishing time smaller than this counts as "about the same time"


# ---- Data Dragon -------------------------------------------------------------
def items_path(data_dir):
    return Path(data_dir) / "ddragon" / "item.json"


def _get_json(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_items(data_dir, get_json=_get_json):
    """Fetch item.json of the newest Data Dragon version once and save it. Returns the saved data."""
    version = get_json(f"{DDRAGON}/api/versions.json")[0]
    data = get_json(f"{DDRAGON}/cdn/{version}/data/en_US/item.json")
    data["version"] = data.get("version") or version
    path = items_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def load_items(data_dir):
    """The saved Data Dragon item data ({"version", "data": {id: item}}), or None when it is not fetched yet."""
    path = items_path(data_dir)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _buyable(item):
    return item.get("gold", {}).get("purchasable", True) and item.get("inStore", True) is not False


def completed_ids(items):
    """Ids (int) of the items that count as completed on Summoner's Rift: bought in the shop, built from other items,
    and building into nothing more that can be bought. Boots, consumables, trinkets and Ornn's upgrades are left
    out."""
    data = items["data"]
    out = set()
    for key, item in data.items():
        tags = set(item.get("tags", []))
        if (not _buyable(item) or not item.get("maps", {}).get("11", True) or not item.get("from")
                or tags & {"Boots", "Consumable", "Trinket"} or item.get("requiredAlly")):
            continue
        if any(i in data and _buyable(data[i]) for i in item.get("into", [])):
            continue
        out.add(int(key))
    return out


def item_name(items, item_id):
    item = (items or {}).get("data", {}).get(str(item_id))
    return item["name"] if item else f"Item {item_id}"


# ---- one game ----------------------------------------------------------------
def purchases(timeline, pid):
    """[(ms, item id)] this participant bought, in game order, with purchases taken back (ITEM_UNDO) left out."""
    out = []
    for frame in timeline["info"]["frames"]:
        for e in frame.get("events", []):
            if e.get("participantId") != pid:
                continue
            if e.get("type") == "ITEM_PURCHASED":
                out.append((e["timestamp"], e["itemId"]))
            elif e.get("type") == "ITEM_UNDO" and e.get("beforeId") and not e.get("afterId"):
                for i in range(len(out) - 1, -1, -1):  # the last purchase of that item is taken back
                    if out[i][1] == e["beforeId"]:
                        del out[i]
                        break
    return out


def first_completed(timeline, puuid, completed, n=SLOTS):
    """[(item id, minute)] of the first n different completed items the player finished, in order. [] when he is not
    in it."""
    pid = participant_id(timeline, puuid)
    if pid is None:
        return []
    out, seen = [], set()
    for t, item in purchases(timeline, pid):
        if item in completed and item not in seen:
            seen.add(item)
            out.append((item, t / MINUTE_MS))
            if len(out) == n:
                break
    return out


def max_order(timeline, puuid):
    """The order he maxed Q, W and E in, as "Q > W > E": by the time each reached 5 points, then (for a game that
    ended first) by points, then by who got its last point first. None when he took no point in them."""
    pid = participant_id(timeline, puuid)
    if pid is None:
        return None
    ups = {s: [] for s in SKILLS}
    for frame in timeline["info"]["frames"]:
        for e in frame.get("events", []):
            if (e.get("type") == "SKILL_LEVEL_UP" and e.get("participantId") == pid and e.get("skillSlot") in ups
                    and e.get("levelUpType", "NORMAL") == "NORMAL"):
                ups[e["skillSlot"]].append(e["timestamp"])
    if not any(ups.values()):
        return None
    key = lambda s: (ups[s][4] if len(ups[s]) >= 5 else math.inf, -len(ups[s]), ups[s][-1] if ups[s] else math.inf)
    return " > ".join(SKILLS[s] for s in sorted(ups, key=key))


_cache = {}  # (folder, match id, puuid, completed) -> game build; only saved timelines are kept


def game_build(folder, row, completed):
    """{"items": [(id, minute)], "order": str or None} for one game row from its saved timeline, or None when the
    timeline is not saved."""
    key = (str(folder), row["match_id"], row["puuid"], frozenset(completed))
    if key not in _cache:
        path = Path(folder) / f"{row['match_id']}.json"
        if not path.exists():
            return None
        tl = json.loads(path.read_text(encoding="utf-8"))
        _cache[key] = {"items": first_completed(tl, row["puuid"], completed), "order": max_order(tl, row["puuid"])}
    return _cache[key]


# ---- many games --------------------------------------------------------------
def side(rows, folder, completed):
    """What one side (the player or high rank) builds over these game rows: games with a saved timeline, and per slot
    the most common item, in how many of the games that got that far, and the average minute that item was finished
    in that slot, plus the average minute of the slot whatever the item; and the most common max order."""
    builds = [b for b in (game_build(folder, r, completed) for r in rows) if b is not None]
    slots = []
    for k in range(SLOTS):
        got = [b["items"][k] for b in builds if len(b["items"]) > k]
        if not got:
            slots.append(None)
            continue
        c = Counter(i for i, _ in got)
        top_n = max(c.values())
        times = {i: [m for j, m in got if j == i] for i in c}
        item = min((i for i in c if c[i] == top_n), key=lambda i: (sum(times[i]) / len(times[i]), i))  # tie: earliest
        slots.append({"item": item, "count": top_n, "of": len(got), "minute": sum(times[item]) / top_n,
                      "slot_minute": sum(m for _, m in got) / len(got)})
    orders = Counter(b["order"] for b in builds if b["order"])
    order = None
    if orders:
        top, n = sorted(orders.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        order = {"order": top, "count": n, "of": sum(orders.values())}
    return {"n": len(builds), "slots": slots, "order": order}


def _later(mine, high):
    d = mine - high
    if abs(d) < SAME_TIME:
        return "about the same time"
    return f"{abs(d):.1f} min {'later' if d > 0 else 'sooner'}"


def sentences(mine, high, items):
    """Plain sentences comparing the player's build with high rank's, slot by slot, then the max order."""
    if not mine["n"]:
        return ["No saved timelines for these games yet."]
    if not high or not high["n"]:
        return ["No high-rank timelines saved for this champion and role, so there is nothing to compare with."]
    out = []
    for k in range(SLOTS):
        m, h = mine["slots"][k], high["slots"][k]
        if m is None or h is None:
            who = "you" if m is None else "high rank"
            out.append(f"{ORDINAL[k]} item: {who} never got this far in these games.")
            continue
        if m["item"] == h["item"]:
            out.append(f"{ORDINAL[k]} item: {item_name(items, m['item'])}, the same as high rank; you finish it at "
                       f"{m['minute']:.1f} min against {h['minute']:.1f} ({_later(m['minute'], h['minute'])}).")
        else:
            out.append(f"{ORDINAL[k]} item: you build {item_name(items, m['item'])} most, high rank "
                       f"{item_name(items, h['item'])}; you finish your {ORDINAL[k]} item at {m['slot_minute']:.1f} "
                       f"min against {h['slot_minute']:.1f} ({_later(m['slot_minute'], h['slot_minute'])}).")
    mo, ho = mine["order"], high["order"]
    if mo and ho:
        same = "the same" if mo["order"] == ho["order"] else "a different order"
        out.append(f"Skill max: you max {mo['order']} ({mo['count']} of {mo['of']} games), high rank "
                   f"{ho['order']} ({ho['count']} of {ho['of']}): {same}.")
    return out


def view(rows, base_rows, folder, items, champion, role):
    """Everything the Build view draws for one champion and role. `items` is the Data Dragon data (load_items)."""
    completed = completed_ids(items)
    picked = [r for r in rows if not r.get("remake") and r["champion"] == champion and r["role"] == role]
    mine = side(picked, folder, completed)
    high = side(base_rows, folder, completed) if base_rows else None
    return {"champion": champion, "role": role, "picked": len(picked), "mine": mine, "high": high,
            "mine_n": mine["n"], "high_n": high["n"] if high else 0, "version": items.get("version"),
            "sentences": sentences(mine, high, items)}


def caption(name, v):
    """The line above the table: whose games, how many, which pick, where the item names come from."""
    where = f"{v['champion']} {v['role']}"
    if not v["picked"]:
        return f"{name}: no saved games on {where}."
    gone = v["picked"] - v["mine_n"]
    return (f"{name}: first three completed items and skill max order in {v['mine_n']} game"
            f"{'' if v['mine_n'] == 1 else 's'} on {where}, from saved timelines; high rank on the same champion and "
            f"role. Boots, consumables and components left out; item names from Data Dragon {v['version']}."
            + (f" {gone} game{' has' if gone == 1 else 's have'} no saved timeline and {'is' if gone == 1 else 'are'} "
               f"left out." if gone else ""))


def cell(s, items, kind="item"):
    """One table cell: 'Malignance, 12 of 18 games, 13.4 min' for an item, 'Q > W > E, 15 of 18 games' for the max
    order, '-' when there is nothing."""
    if s is None:
        return "-"
    if kind == "order":
        return f"{s['order']}, {s['count']} of {s['of']} game{'' if s['of'] == 1 else 's'}"
    return (f"{item_name(items, s['item'])}, {s['count']} of {s['of']} game{'' if s['of'] == 1 else 's'}, "
            f"{s['minute']:.1f} min")


def table(v, items):
    """[(row name, you, high rank)]: the three item slots, then the skill max order."""
    mine, high = v["mine"], v["high"]
    rows = [(f"{ORDINAL[k]} item", cell(mine["slots"][k], items), cell(high["slots"][k] if high else None, items))
            for k in range(SLOTS)]
    rows.append(("Skill max order", cell(mine["order"], items, "order"),
                 cell(high["order"] if high else None, items, "order")))
    return rows
