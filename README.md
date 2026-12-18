# Epoch

Epoch is the product name for Michael's Riot personal API key application: a private tool that pulls his own League match history after games (Riot ID KONNOR#1983, region NA) and compares his stats (CS, gold, XP, vision at set minutes) to high-rank averages. It never runs during a match.

## Status

Skeleton: the Riot client and a `pull` command that lists recent match ids. The stat comparison is not built yet.

## Use

Python 3.10+, no third-party packages.

```
python -m epoch pull --riot-id KONNOR#1983 --count 5
python -m unittest discover -s tests
```

The Riot key is read at runtime from `C:\Users\mikel\.jobatory-secrets\riot-key.txt` (one line; override the path with `EPOCH_RIOT_KEY_FILE`). It is sent only in the `X-Riot-Token` header and is never printed, logged or committed.

## Riot API

- Account-V1 by Riot ID and Match-V5 (ids, match, timeline), all on the `americas` regional route (NA).
- Rate limits: on HTTP 429 the client waits the `Retry-After` seconds and retries; 5xx gets a short backoff. 401/403 means the key is missing, expired or rejected.
