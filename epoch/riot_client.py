"""Minimal Riot API client: Account-V1 by Riot ID, Match-V5 ids / match / timeline.

Stdlib only. The key is read at runtime from a file and sent only in the
X-Riot-Token header; it is never put in a URL, an error message or a log.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KEY_FILE = Path(os.environ.get("EPOCH_RIOT_KEY_FILE", r"C:\Users\mikel\.jobatory-secrets\riot-key.txt"))
REGIONAL = "americas"  # NA account + match routing
MAX_RETRIES = 5
# Dev key limits: 20 req/s and 100 per 2 min. 1.2 s between requests keeps under both.
# ponytail: fixed spacing, a sliding window if pulls of hundreds of matches matter.
MIN_INTERVAL = 1.2


class RiotError(Exception):
    pass


def read_key(path=KEY_FILE):
    try:
        key = Path(path).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise RiotError(f"Riot key file not found: {path}") from None
    # The file may hold a pasted developer-portal page: the last Riot key token is the current key.
    found = re.findall(r"RGAPI[-][0-9A-Za-z-]+", key)
    key = found[-1] if found else key
    if not key or any(c.isspace() for c in key):
        raise RiotError(f"Riot key file has no usable key: {path}")
    return key


def split_riot_id(riot_id):
    name, sep, tag = riot_id.rpartition("#")
    if not sep or not name or not tag:
        raise ValueError(f"Riot ID must look like Name#TAG, got {riot_id!r}")
    return name, tag


class RiotClient:
    def __init__(self, key=None, region=REGIONAL, urlopen=urllib.request.urlopen, sleep=time.sleep,
                 min_interval=MIN_INTERVAL, log=None):
        self._key = key or read_key()
        self._log = log  # called with "GET <path and query>" for every request sent; the key is only in a header
        self.base = f"https://{region}.api.riotgames.com"
        self._urlopen = urlopen
        self._sleep = sleep
        self._min_interval = min_interval
        self._last = None

    def __repr__(self):  # never show the key
        return f"RiotClient(base={self.base!r})"

    def get(self, path, **params):
        query = "?" + urllib.parse.urlencode(params) if params else ""
        url = self.base + path + query
        # A named User-Agent: the default Python-urllib one gets a Cloudflare 1010 block.
        req = urllib.request.Request(url, headers={"X-Riot-Token": self._key, "User-Agent": "epoch/0.1"})
        for attempt in range(MAX_RETRIES + 1):
            wait = self._last + self._min_interval - time.monotonic() if self._last is not None else 0
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            if self._log:
                self._log(f"GET {path}{query}")
            try:
                with self._urlopen(req, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    try:
                        why = json.loads(e.read())["status"]["message"].replace(self._key, "<key>")
                    except Exception:
                        why = "no detail"
                    raise RiotError(f"Riot key rejected (HTTP {e.code}: {why}); personal keys must be approved and not expired") from None
                if e.code == 404:
                    raise RiotError(f"Not found: {path}") from None
                if (e.code == 429 or e.code >= 500) and attempt < MAX_RETRIES:
                    # 429: Riot says how long to wait; 5xx: short backoff.
                    wait = float(e.headers.get("Retry-After") or 2 ** attempt) if e.headers else 2 ** attempt
                    self._sleep(wait)
                    continue
                raise RiotError(f"Riot API HTTP {e.code} on {path}") from None
        raise RiotError(f"Gave up on {path} after {MAX_RETRIES} retries")  # pragma: no cover

    def account_by_riot_id(self, game_name, tag_line):
        q = urllib.parse.quote
        return self.get(f"/riot/account/v1/accounts/by-riot-id/{q(game_name)}/{q(tag_line)}")

    def match_ids(self, puuid, count=20, start=0, queue=None, start_time=None):
        """Newest first. start_time (seconds since 1970): only games from then on."""
        extra = {"queue": queue} if queue else {}
        if start_time is not None:
            extra["startTime"] = int(start_time)
        return self.get(f"/lol/match/v5/matches/by-puuid/{puuid}/ids", start=start, count=count, **extra)

    def match(self, match_id):
        return self.get(f"/lol/match/v5/matches/{match_id}")

    def timeline(self, match_id):
        return self.get(f"/lol/match/v5/matches/{match_id}/timeline")
