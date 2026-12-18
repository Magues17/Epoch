"""You vs high rank, one page. Run: python -m epoch app  (or: streamlit run epoch/app.py)."""
import argparse
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # streamlit run puts only epoch/ on the path

from epoch.baseline import load_baseline
from epoch.compare import average, biggest_gaps, compare, gap_sentence, main_role
from epoch.summary import load_saved, summarize

ap = argparse.ArgumentParser()
ap.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent.parent / "data")
DATA_DIR = ap.parse_known_args()[0].data_dir


@st.cache_data
def load(data_dir):
    account, matches = load_saved(data_dir)
    rows, avgs = summarize(matches, account["puuid"])  # remakes already left out
    targets = {c["champion"]: main_role(rows, c["champion"]) for c in avgs}
    return account, rows, [c["champion"] for c in avgs], targets, load_baseline(Path(data_dir) / "baseline", targets)


st.title("Epoch: you vs high rank")
try:
    account, rows, champs, targets, base = load(str(DATA_DIR))
except FileNotFoundError:
    st.error(f"Nothing saved in {DATA_DIR}. Run: python -m epoch pull --riot-id Name#TAG --count 20")
    st.stop()

games = {c: sum(r["champion"] == c for r in rows) for c in champs}
champ = st.selectbox("Champion", champs, index=0, format_func=lambda c: f"{c} ({games[c]} games)")
role = targets[champ]
mine_rows = [r for r in rows if r["champion"] == champ and r["role"] == role]
base_rows = base.get(champ, [])
st.caption(f"{account.get('gameName')}#{account.get('tagLine')} on {champ} {role}: {len(mine_rows)} of your games "
           f"vs {len(base_rows)} NA Master+ ranked games. Remakes left out.")

mine, high = average(mine_rows), average(base_rows)
if not high:
    st.warning(f"No high-rank games saved yet for {champ} {role}. Run: python -m epoch baseline")
    st.stop()

lines = compare(mine, high)
fmt = {"kda": "{:.2f}", "deaths": "{:.1f}", "cs_min": "{:.1f}", "gold_min": "{:.0f}", "vision_min": "{:.2f}",
       "dmg_share": "{:.0%}", "kp": "{:.0%}", "win_rate": "{:.0%}"}
st.dataframe(
    [{"Stat": l["label"], "You": fmt[l["key"]].format(l["you"]), "High rank": fmt[l["key"]].format(l["high_rank"]),
      "You as % of high rank": round(max(0.0, 1 + l["gap"]) * 100)} for l in lines],
    hide_index=True, width="stretch",
    column_config={"You as % of high rank": st.column_config.ProgressColumn(
        help="100% = high-rank level; for deaths, fewer is better", format="%d%%", min_value=0, max_value=200)},
)

st.subheader("Biggest gaps")
gaps = biggest_gaps(lines)
if not gaps:
    st.write("You are at or above the high-rank average on every stat here.")
for l in gaps:
    st.markdown(f"- {gap_sentence(l, champ)}")
if len(base_rows) < 10:
    st.caption(f"Only {len(base_rows)} high-rank games for {champ} {role}: read these numbers loosely.")
