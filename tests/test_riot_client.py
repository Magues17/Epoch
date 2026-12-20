import io
import json
import unittest
import urllib.error

from epoch.riot_client import RiotClient, RiotError, split_riot_id


def ok(body):
    return io.BytesIO(json.dumps(body).encode())


def http_error(code, headers=None):
    return urllib.error.HTTPError("https://x", code, "err", headers or {}, None)


class FakeOpen:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class RiotClientTest(unittest.TestCase):
    def test_split_riot_id(self):
        self.assertEqual(split_riot_id("KONNOR#1983"), ("KONNOR", "1983"))
        with self.assertRaises(ValueError):
            split_riot_id("KONNOR")

    def test_routing_and_key_header(self):
        fake = FakeOpen(ok({"puuid": "p1"}), ok(["NA1_1", "NA1_2"]))
        c = RiotClient(key="SECRET", urlopen=fake, sleep=lambda s: None)
        self.assertEqual(c.account_by_riot_id("KONNOR", "1983")["puuid"], "p1")
        self.assertEqual(c.match_ids("p1", count=2), ["NA1_1", "NA1_2"])
        first, second = fake.requests
        self.assertEqual(first.full_url, "https://americas.api.riotgames.com/riot/account/v1/accounts/by-riot-id/KONNOR/1983")
        self.assertEqual(second.full_url, "https://americas.api.riotgames.com/lol/match/v5/matches/by-puuid/p1/ids?start=0&count=2")
        self.assertEqual(first.get_header("X-riot-token"), "SECRET")
        self.assertNotIn("SECRET", first.full_url)
        self.assertNotIn("SECRET", repr(c))

    def test_start_time_asks_only_for_games_since_then(self):
        fake = FakeOpen(ok([]))
        c = RiotClient(key="SECRET", urlopen=fake, sleep=lambda s: None)
        self.assertEqual(c.match_ids("p1", count=100, start_time=1766000000), [])
        self.assertEqual(fake.requests[0].full_url, "https://americas.api.riotgames.com/lol/match/v5/matches/by-puuid/p1/ids"
                                                    "?start=0&count=100&startTime=1766000000")

    def test_log_gets_one_line_per_request_sent_and_never_the_key(self):
        lines = []
        fake = FakeOpen(http_error(429, {"Retry-After": "1"}), ok({"metadata": {}}), ok(["NA1_1"]))
        c = RiotClient(key="SECRET", urlopen=fake, sleep=lambda s: None, min_interval=0, log=lines.append)
        c.match("NA1_1")  # sent twice: the 429, then the answer
        c.match_ids("p1", count=2)
        self.assertEqual(lines, ["GET /lol/match/v5/matches/NA1_1", "GET /lol/match/v5/matches/NA1_1",
                                 "GET /lol/match/v5/matches/by-puuid/p1/ids?start=0&count=2"])
        self.assertFalse(any("SECRET" in line for line in lines))

    def test_429_waits_retry_after_then_succeeds(self):
        waits = []
        fake = FakeOpen(http_error(429, {"Retry-After": "3"}), ok({"metadata": {}}))
        c = RiotClient(key="SECRET", urlopen=fake, sleep=waits.append, min_interval=0)
        self.assertEqual(c.match("NA1_1"), {"metadata": {}})
        self.assertEqual(waits, [3.0])

    def test_rejected_key_message_has_no_key(self):
        c = RiotClient(key="SECRET", urlopen=FakeOpen(http_error(403)), sleep=lambda s: None)
        with self.assertRaises(RiotError) as cm:
            c.timeline("NA1_1")
        self.assertIn("rejected", str(cm.exception))
        self.assertNotIn("SECRET", str(cm.exception))

    def test_read_key_takes_last_token_from_pasted_page(self):
        import tempfile, os
        from epoch.riot_client import read_key
        P = "RGAPI" + "-"  # keep the literal key prefix out of the repo
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "k.txt")
            with open(f, "w") as fh:
                fh.write(f"{P}old\n\nGeneral Info\nAPI Key{P}new\nRate Limits")
            self.assertEqual(read_key(f), P + "new")
            with open(f, "w") as fh:
                fh.write("not a key at all")
            with self.assertRaises(RiotError) as cm:
                read_key(f)
            self.assertNotIn("not a key", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
