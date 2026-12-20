"""You vs high rank, one page. Run: python -m epoch app  (or: streamlit run epoch/app.py)."""
import argparse
import sys
from pathlib import Path

import altair as alt
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # streamlit run puts only epoch/ on the path

from epoch.baseline import collect, load_baseline
from epoch.compare import (average, biggest_gaps, compare, gap_sentence, low_confidence, main_role, sample_line,
                           stat_set_line)
from epoch.matches import game_lines, game_sample_line, game_title, match_list
from epoch.players import file_log, list_players, load_player, pulled_line
from epoch.riot_client import RiotClient, RiotError
from epoch.summary import load_saved, summarize
from epoch import deaths, timelines, trend

ap = argparse.ArgumentParser()
ap.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent.parent / "data")
DATA_DIR = ap.parse_known_args()[0].data_dir
BASE_DIR = DATA_DIR / "baseline"
TL_DIR = timelines.timelines_dir(DATA_DIR)


@st.cache_data
def load(player_dir):
    account, matches = load_saved(player_dir)
    rows, avgs = summarize(matches, account["puuid"])  # remakes already left out
    targets = {c["champion"]: main_role(rows, c["champion"]) for c in avgs}
    return account, rows, [c["champion"] for c in avgs], targets, load_baseline(BASE_DIR, targets)


@st.cache_data
def base_for(champ, role):
    """High-rank rows for a champion and role that is not the champion's main role (one game off-role)."""
    return load_baseline(BASE_DIR, {champ: role})[champ]


def sample_caption(mine_n, high_n):
    """The sample-size line under a comparison; orange with the flag when it is low confidence."""
    line = sample_line(mine_n, high_n)
    st.caption(f":orange[{line}]" if low_confidence(mine_n, high_n) else line)


st.title("Epoch: you vs high rank")
with st.container(border=True):
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    riot_id = left.text_input("Riot ID (NA)", value="KONNOR#1983", help="Anyone's Name#TAG on NA; no key needed from them")
    if right.button("Load games", help="A new player: the last 20 games. A saved player: only the games since the "
                                       "newest saved one."):
        try:
            with st.spinner(f"Checking Riot for new games of {riot_id}"):
                got = load_player(riot_id, DATA_DIR, log=file_log(DATA_DIR / "pull.log"))
            if got["new"]:
                load.clear()
            st.session_state["player"] = str(got["folder"])
            st.caption(pulled_line(got["label"], got["new"]))
        except (RiotError, ValueError) as e:
            st.error(str(e))
    players = list_players(DATA_DIR)
    if not players:
        st.info("No player loaded yet. Type a Riot ID and press Load.")
        st.stop()
    dirs = [str(p["dir"]) for p in players]
    labels = {str(p["dir"]): p["label"] for p in players}
    if st.session_state.get("player") not in dirs:  # first visit: the player in the box (KONNOR#1983), else the first
        typed = [d for d in dirs if labels[d].lower() == riot_id.strip().lower()]
        st.session_state["player"] = (typed or dirs)[0]
    player_dir = st.selectbox("Player", dirs, key="player", format_func=labels.get)

try:
    account, rows, champs, targets, base = load(player_dir)
except FileNotFoundError:
    st.error(f"Nothing saved in {player_dir}. Load the player again.")
    st.stop()
if not champs:
    st.warning("No games to compare for this player (remakes are left out).")
    st.stop()

FMT = {"kda": "{:.2f}", "deaths": "{:.1f}", "cs_min": "{:.1f}", "gold_min": "{:.0f}", "vision_min": "{:.2f}",
       "dmg_share": "{:.0%}", "kp": "{:.0%}", "win_rate": "{:.0%}", "assists": "{:.1f}", "xp_min": "{:.0f}",
       "wards_placed_10": "{:.1f}", "wards_killed_10": "{:.1f}"}
BAR = {"You as % of high rank": st.column_config.ProgressColumn(
    help="100% = high-rank level; for deaths, fewer is better", format="%d%%", min_value=0, max_value=200)}


def stat_table(lines):
    st.dataframe(
        [{"Stat": l["label"], "You": FMT[l["key"]].format(l["you"]), "High rank": FMT[l["key"]].format(l["high_rank"]),
          "You as % of high rank": round(max(0.0, 1 + l["gap"]) * 100)} for l in lines],
        hide_index=True, width="stretch", column_config=BAR)


def matches_section():
    """Matches: one row per recent game; the picked row next to the high-rank baseline for its champion and role."""
    st.subheader("Matches")
    st.caption(f"{account.get('gameName')}#{account.get('tagLine')}: last {len(rows)} games, newest first. "
               "Remakes left out. Pick a game to see it next to high rank.")
    picked = st.dataframe(match_list(rows), hide_index=True, width="stretch", key="matches",
                          on_select="rerun", selection_mode="single-row").selection.rows
    if not picked:
        return
    row = rows[picked[0]]
    g_champ, g_role = row["champion"], row["role"]
    st.markdown(f"**{game_title(row)}**")
    g_base = base.get(g_champ, []) if targets.get(g_champ) == g_role else base_for(g_champ, g_role)
    g_lines = game_lines(row, g_base)
    if g_lines is None:
        st.warning(f"No high-rank games saved yet for {g_champ} {g_role}.")
        return
    st.caption(stat_set_line(g_role, average(g_base)))
    stat_table(g_lines)
    line = game_sample_line(len(g_base))
    st.caption(f":orange[{line}]" if len(g_base) < 10 else line)
    gaps = biggest_gaps(g_lines)
    if not gaps:
        st.write("At or above the high-rank average on every stat in this game.")
    for l in gaps:
        st.markdown(f"- {gap_sentence(l, g_champ)}")


def trend_section():
    """Trend: the rolling average of the saved games per stat, with the high-rank average as a flat line."""
    st.subheader("Trend")
    t_champs, t_roles = (dict(found) for found in trend.options(rows))
    games_of = lambda everything, found: lambda v: everything if v is None else f"{v} ({found[v]} game{'' if found[v] == 1 else 's'})"
    left, right = st.columns(2)
    t_champ = left.selectbox("Champion", [None] + list(t_champs), key="trend_champ",
                             format_func=games_of("All champions", t_champs))
    t_role = right.selectbox("Role", [None] + list(t_roles), key="trend_role", format_func=games_of("All roles", t_roles))
    pair_base = lambda c, r: base.get(c, []) if targets.get(c) == r else base_for(c, r)
    t = trend.trend(rows, pair_base, t_champ, t_role)
    you = f"{account.get('gameName')}#{account.get('tagLine')}"
    st.caption(trend.caption(you, t))
    if t["ref"]:
        sample_caption(len(t["games"]), t["high_n"])
    if t["missing"]:
        st.caption(f":orange[{trend.missing_note(t)}]")
    if not t["games"]:
        return
    mine_name = f"{you}, last {t['window']} games"
    for key, label, _ in trend.STATS:
        st.markdown(f"**{label}**")
        data, lines, colors = {"Game": t["x"], mine_name: t["series"][key]}, [mine_name], ["#e8731a"]
        if t["ref"]:
            data["High rank"] = [t["ref"][key]] * len(t["x"])
            lines, colors = lines + ["High rank"], colors + ["#1f5fbf"]
        st.line_chart(data, x="Game", y=lines, color=colors, x_label="Game (oldest to newest)", y_label=label, height=260)
        st.write(t["sentences"][key])


def deaths_section():
    """Deaths: where on a plain outline of Summoner's Rift the player died, and his deaths a game by minute bucket
    against high rank on the same champion and role. From saved timelines only."""
    st.subheader("Deaths")
    d_champs, d_roles = (dict(found) for found in trend.options(rows))
    games_of = lambda everything, found: lambda v: everything if v is None else f"{v} ({found[v]} game{'' if found[v] == 1 else 's'})"
    left, right = st.columns(2)
    d_champ = left.selectbox("Champion", [None] + list(d_champs), key="deaths_champ",
                             format_func=games_of("All champions", d_champs))
    d_role = right.selectbox("Role", [None] + list(d_roles), key="deaths_role", format_func=games_of("All roles", d_roles))
    pair_base = lambda c, r: base.get(c, []) if targets.get(c) == r else base_for(c, r)
    v = deaths.view(rows, pair_base, TL_DIR, d_champ, d_role)
    you = f"{account.get('gameName')}#{account.get('tagLine')}"
    st.caption(deaths.caption(you, v))
    if v["high_avg"]:
        sample_caption(v["mine_n"], v["high_n"])
    if v["missing"]:
        st.caption(f":orange[{deaths.missing_note(v)}]")
    if not v["mine_n"]:
        return
    st.markdown("**Where you died**")
    scale = alt.Scale(domain=[0, deaths.MAP_MAX])
    axis = dict(scale=scale, axis=None)
    shapes = [{"shape": n, "kind": kind, "order": k, "x": x, "y": y}
              for n, (kind, line) in enumerate(deaths.outline()) for k, (x, y) in enumerate(line)]
    outline = alt.Chart(alt.Data(values=shapes)).mark_line().encode(
        x=alt.X("x:Q", **axis), y=alt.Y("y:Q", **axis), detail="shape:N", order="order:Q",
        color=alt.Color("kind:N", scale=alt.Scale(domain=["border", "base", "lane", "river"],
                                                  range=["#888888", "#888888", "#b5a27a", "#5b8fc7"]), legend=None),
        strokeWidth=alt.condition("datum.kind == 'lane'", alt.value(6), alt.value(2)))
    dots = alt.Chart(alt.Data(values=[{**p, "minutes": deaths.LABELS[p["bucket"]], "minute": round(p["minute"], 1)}
                                      for p in v["points"]])).mark_circle(size=90, opacity=0.9, stroke="#222222",
                                                                          strokeWidth=1).encode(
        x=alt.X("x:Q", **axis), y=alt.Y("y:Q", **axis),
        color=alt.Color("minutes:N", title="Minutes", scale=alt.Scale(domain=deaths.LABELS, range=deaths.COLORS),
                        legend=alt.Legend(orient="bottom", direction="horizontal")),
        tooltip=[alt.Tooltip("minute:Q", title="Minute"), alt.Tooltip("match_id:N", title="Match")])
    st.altair_chart((outline + dots).resolve_scale(color="independent").properties(width=460, height=460),
                    width="content", height=555)  # 460 for the map, the rest for the legend under it
    st.markdown("**Deaths by minute**")
    bars = [{"Minutes": label, "Who": f"{you}, deaths a game", "Deaths a game": mine}
            for label, _, mine, _ in deaths.table(v)]
    if v["high_avg"]:
        bars += [{"Minutes": label, "Who": "High rank, deaths a game", "Deaths a game": high}
                 for label, _, _, high in deaths.table(v)]
    who = [f"{you}, deaths a game"] + (["High rank, deaths a game"] if v["high_avg"] else [])
    st.altair_chart(alt.Chart(alt.Data(values=bars)).mark_bar().encode(
        x=alt.X("Minutes:N", sort=deaths.LABELS, axis=alt.Axis(labelAngle=0)), xOffset=alt.XOffset("Who:N", sort=who),
        y=alt.Y("Deaths a game:Q"), color=alt.Color("Who:N", title=None, sort=who,
                                                    scale=alt.Scale(domain=who, range=["#e8731a", "#1f5fbf"][:len(who)]),
                                                    legend=alt.Legend(orient="bottom", labelLimit=0)),
        tooltip=["Minutes:N", "Who:N", alt.Tooltip("Deaths a game:Q", format=".2f")]).properties(height=280),
        width="stretch")
    st.write("Your deaths in all: " + ", ".join(f"{label} min {n}" for label, n, _, _ in deaths.table(v)) + ".")
    st.write(v["sentence"])


games = {c: sum(r["champion"] == c for r in rows) for c in champs}
champ = st.selectbox("Champion", champs, index=0, format_func=lambda c: f"{c} ({games[c]} games)")
role = targets[champ]
mine_rows = [r for r in rows if r["champion"] == champ and r["role"] == role]
base_rows = base.get(champ, [])
st.caption(f"{account.get('gameName')}#{account.get('tagLine')} on {champ} {role}: {len(mine_rows)} games "
           f"vs {len(base_rows)} NA Master+ ranked games. Remakes left out.")

mine, high = average(mine_rows), average(base_rows)
if not high:
    st.warning(f"No high-rank games saved yet for {champ} {role}.")
    if st.button(f"Fetch NA Master+ games for {champ} {role} (up to 10 minutes)"):
        try:
            with st.spinner(f"Looking through NA Master+ games for {champ} {role}"):
                collect({champ: role}, BASE_DIR, max_minutes=10, log=lambda m: None)
            load.clear()
            st.rerun()
        except RiotError as e:
            st.error(str(e))
    matches_section()
    trend_section()
    deaths_section()
    st.stop()

lines = compare(mine, high, role)  # the stat set of this role: support, or laner and jungle
st.caption(stat_set_line(role, high))
stat_table(lines)
sample_caption(len(mine_rows), len(base_rows))

st.subheader("Biggest gaps")
gaps = biggest_gaps(lines)
if not gaps:
    st.write("You are at or above the high-rank average on every stat here.")
for l in gaps:
    st.markdown(f"- {gap_sentence(l, champ)}")
sample_caption(len(mine_rows), len(base_rows))

heading = st.empty()  # filled once the view is picked, so the heading stays above the selector
metric = st.radio("Minute by minute", list(timelines.METRICS), horizontal=True, label_visibility="collapsed",
                  format_func=lambda k: timelines.METRICS[k]["name"])  # which view the one chart shows
info = timelines.METRICS[metric]
heading.subheader(f"{info['name']} minute by minute")
missing = [r["match_id"] for r in mine_rows + base_rows if not (TL_DIR / f"{r['match_id']}.json").exists()]
if missing:
    try:
        with st.spinner(f"Fetching minute-by-minute data for {len(missing)} games (about {len(missing) * 1.2:.0f} seconds)"):
            timelines.fetch_timelines(missing, TL_DIR, RiotClient(), log=lambda m: None)
    except RiotError as e:
        st.error(str(e))
mine_curves = timelines.curves_for(mine_rows, TL_DIR, metric)
high_curves = timelines.curves_for(base_rows, TL_DIR, metric)
mine_curve, high_curve = timelines.average_curve(mine_curves), timelines.average_curve(high_curves)
you = f"{account.get('gameName')}#{account.get('tagLine')}"
st.line_chart({"Minute": list(range(len(mine_curve))), you: mine_curve, "High rank": high_curve},
              x="Minute", y=[you, "High rank"], color=["#e8731a", "#1f5fbf"], x_label="Minute", y_label=info["axis"])
st.write(timelines.gap_sentence(mine_curve, high_curve, metric=metric))
sample_caption(len(mine_curves), len(high_curves))  # games with minute-by-minute data

matches_section()
trend_section()
deaths_section()
