import argparse
import sys

from .riot_client import RiotClient, RiotError, split_riot_id


def main(argv=None):
    p = argparse.ArgumentParser(prog="epoch", description="Epoch: post-game League match history (never run during a match).")
    sub = p.add_subparsers(dest="cmd", required=True)
    pull = sub.add_parser("pull", help="list your most recent match ids")
    pull.add_argument("--riot-id", required=True, help="Name#TAG, e.g. KONNOR#1983")
    pull.add_argument("--count", type=int, default=5)
    args = p.parse_args(argv)

    try:
        name, tag = split_riot_id(args.riot_id)
        client = RiotClient()
        account = client.account_by_riot_id(name, tag)
        ids = client.match_ids(account["puuid"], count=args.count)
    except (RiotError, ValueError) as e:
        print(f"epoch: {e}", file=sys.stderr)
        return 1
    print(f"{account.get('gameName', name)}#{account.get('tagLine', tag)}: last {len(ids)} matches")
    for mid in ids:
        print(mid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
