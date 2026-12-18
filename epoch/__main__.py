import argparse
import json
import sys
from pathlib import Path

from .riot_client import RiotClient, RiotError, split_riot_id
from .summary import format_summary, load_saved, summarize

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


def main(argv=None):
    p = argparse.ArgumentParser(prog="epoch", description="Epoch: post-game League match history (never run during a match).")
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("pull", help="save your most recent matches as raw JSON under data/")
    pl.add_argument("--riot-id", required=True, help="Name#TAG, e.g. KONNOR#1983")
    pl.add_argument("--count", type=int, default=5)
    sub.add_parser("summary", help="per-game stats and averages per champion from saved matches")
    args = p.parse_args(argv)
    try:
        return {"pull": pull, "summary": summary}[args.cmd](args)
    except (RiotError, ValueError) as e:
        print(f"epoch: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
