import argparse
import json
import subprocess
import sys
from pathlib import Path

from .riot_client import RiotClient, RiotError, split_riot_id
from .summary import format_summary, load_saved, summarize
from .compare import main_role
from .baseline import PER_CHAMP

# Raw match JSON stays here only; data/ is gitignored and never committed.
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def pull(args):
    name, tag = split_riot_id(args.riot_id)
    client = RiotClient()
    account = client.account_by_riot_id(name, tag)
    ids = client.match_ids(account["puuid"], count=args.count)
    matches_dir = args.data_dir / "matches"
    matches_dir.mkdir(parents=True, exist_ok=True)
    (args.data_dir / "account.json").write_text(json.dumps(account), encoding="utf-8")
    print(f"{account.get('gameName', name)}#{account.get('tagLine', tag)}: last {len(ids)} matches")
    for mid in ids:
        path = matches_dir / f"{mid}.json"
        if path.exists():  # a saved match never changes; skip the request
            print(f"{mid} already saved")
            continue
        path.write_text(json.dumps(client.match(mid)), encoding="utf-8")
        print(f"{mid} saved")
    return 0


def summary(args):
    try:
        account, matches = load_saved(args.data_dir)
    except FileNotFoundError:
        print(f"epoch: nothing saved in {args.data_dir}; run epoch pull first", file=sys.stderr)
        return 1
    rows, avgs = summarize(matches, account["puuid"])
    print(f"{account.get('gameName')}#{account.get('tagLine')}: {len(rows)} games")
    print(format_summary(rows, avgs))
    return 0


def my_targets(rows):
    """{champion: role} for every champion in your saved games (remakes left out), your main role on it."""
    return {c: main_role(rows, c) for c in dict.fromkeys(r["champion"] for r in rows)}


def baseline(args):
    from .baseline import collect, load_baseline
    from .players import parse_riot_id, player_slug, players_dir
    games_dir = players_dir(args.data_dir) / player_slug(*parse_riot_id(args.player)) if args.player else args.data_dir
    try:
        account, matches = load_saved(games_dir)
    except FileNotFoundError:
        print(f"epoch: nothing saved in {games_dir}; run epoch pull (or load the player on the page) first", file=sys.stderr)
        return 1
    rows, _ = summarize(matches, account["puuid"])
    targets = my_targets(rows)
    if args.champion:
        if args.champion not in targets:
            print(f"epoch: no saved games on {args.champion}; champions: {', '.join(targets)}", file=sys.stderr)
            return 1
        targets = {args.champion: targets[args.champion]}
    print(f"targets: {targets}", flush=True)
    collect(targets, args.data_dir / "baseline", per_champ=args.per_champ, max_minutes=args.max_minutes,
            log=lambda m: print(m, flush=True))
    for champ, rs in load_baseline(args.data_dir / "baseline", targets).items():
        print(f"{champ:<13} {targets[champ]:<8} {len(rs)} high-rank games")
    return 0


def app(args):
    script = Path(__file__).resolve().parent / "app.py"
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(script), "--server.address", "127.0.0.1", "--", "--data-dir", str(args.data_dir)])


def main(argv=None):
    p = argparse.ArgumentParser(prog="epoch", description="Epoch: post-game League match history (never run during a match).")
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("pull", help="save your most recent matches as raw JSON under data/")
    pl.add_argument("--riot-id", required=True, help="Name#TAG, e.g. KONNOR#1983")
    pl.add_argument("--count", type=int, default=5)
    sub.add_parser("summary", help="per-game stats and averages per champion from saved matches")
    bl = sub.add_parser("baseline", help="save NA Master+ ranked games on your champions and roles under data/baseline/")
    bl.add_argument("--per-champ", type=int, default=PER_CHAMP, help="high-rank games wanted per champion and role")
    bl.add_argument("--champion", help="only this champion (as Riot spells it, e.g. Malzahar); default: every champion you played")
    bl.add_argument("--max-minutes", type=float, default=15)
    bl.add_argument("--player", help="Name#TAG of a player loaded on the page (data/players/); default: your own pull")
    sub.add_parser("app", help="open the you-vs-high-rank page (Streamlit)")
    args = p.parse_args(argv)
    try:
        return {"pull": pull, "summary": summary, "baseline": baseline, "app": app}[args.cmd](args)
    except (RiotError, ValueError) as e:
        print(f"epoch: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
