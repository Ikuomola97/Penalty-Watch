import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

APP_DIR = Path(__file__).parent
DB_PATH = APP_DIR / "penalty_watch.db"
BASE_URL = "https://v3.football.api-sports.io"

# API-Football league IDs. Add/remove competitions in the sidebar.
LEAGUES = {
    "England - Premier League": 39,
    "England - Championship": 40,
    "England - League One": 41,
    "England - League Two":  42,
    "Spain - La Liga": 140,
    "Spain - Segunda División": 141,
    "Germany - Bundesliga": 78,
    "Germany - 2. Bundesliga": 79,
    "Italy - Serie A": 135,
    "Italy - Serie B": 136,
    "France - Ligue 1": 61,
    "France - Ligue 2": 62,
    "Netherlands - Eredivisie": 88,
    "Netherlands - Eerste Divisie": 89,
    "Portugal - Primeira Liga": 94,
    "Belgium - Pro League": 144,
    "Turkey - Süper Lig": 203,
    "Turkey - 1. Lig": 204,
    "UEFA - Champions League": 2,
    "UEFA - Europa League": 3,
    "UEFA - Conference League": 848,
}

# Correct the League Two ID explicitly (kept separate to make edits easy).
LEAGUES["England - League Two"] =  42


def db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS missed_penalties (
            fixture_id INTEGER NOT NULL,
            event_key TEXT NOT NULL,
            match_date TEXT,
            league TEXT,
            home_team TEXT,
            away_team TEXT,
            score TEXT,
            minute TEXT,
            player TEXT,
            team TEXT,
            detail TEXT,
            PRIMARY KEY (fixture_id, event_key)
        )
    """)
    return con


def api_get(path, params, api_key):
    response = requests.get(
        f"{BASE_URL}/{path}",
        headers={"x-apisports-key": api_key},
        params=params,
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise RuntimeError(str(payload["errors"]))
    return payload.get("response", []), payload.get("results", 0)


def season_for(day):
    # Football seasons generally start in the second half of the calendar year.
    return day.year if day.month >= 7 else day.year - 1


def scan_period(api_key, selected_leagues, start_day, end_day, progress):
    found = []
    errors = []
    days = [start_day + timedelta(days=i) for i in range((end_day - start_day).days + 1)]
    total = max(1, len(days) * len(selected_leagues))
    done = 0

    for league_name in selected_leagues:
        league_id = LEAGUES[league_name]
        for day in days:
            try:
                fixtures, _ = api_get(
                    "fixtures",
                    {"date": day.isoformat(), "league": league_id, "season": season_for(day), "timezone": "Europe/London"},
                    api_key,
                )
                for fixture in fixtures:
                    fixture_id = fixture["fixture"]["id"]
                    status = fixture["fixture"]["status"]["short"]
                    # Only inspect completed or currently active matches.
                    if status in {"NS", "PST", "CANC", "ABD"}:
                        continue
                    events, _ = api_get("fixtures/events", {"fixture": fixture_id}, api_key)
                    teams = fixture["teams"]
                    goals = fixture.get("goals", {})
                    score = f'{goals.get("home")}-{goals.get("away")}'
                    for index, event in enumerate(events):
                        detail = str(event.get("detail", "") or "")
                        event_type = str(event.get("type", "") or "")
                        combined = f"{event_type} {detail}".lower()
                        if "missed penalty" not in combined:
                            continue
                        # Do not mix penalty shootout attempts with in-match penalties.
                        if "shootout" in combined:
                            continue
                        player = (event.get("player") or {}).get("name") or "Unknown"
                        team = (event.get("team") or {}).get("name") or "Unknown"
                        minute = event.get("time", {}).get("elapsed")
                        extra = event.get("time", {}).get("extra")
                        minute_text = f"{minute}'" if minute is not None else "Minute unknown"
                        if extra:
                            minute_text = f"{minute}+{extra}'"
                        found.append({
                            "fixture_id": fixture_id,
                            "event_key": f"{index}:{event.get('time', {}).get('elapsed')}:{player}",
                            "date": day.isoformat(),
                            "competition": league_name,
                            "match": f'{teams["home"]["name"]} vs {teams["away"]["name"]}',
                            "score": score,
                            "minute": minute_text,
                            "player": player,
                            "team": team,
                            "event_detail": detail,
                        })
            except Exception as exc:
                errors.append(f"{league_name} | {day.isoformat()}: {exc}")
            done += 1
            progress.progress(done / total)
    return found, errors


st.set_page_config(page_title="Penalty Watch", page_icon="⚽", layout="wide")
st.title("⚽ Penalty Watch")
st.caption("Daily and weekly tracker for missed in-match penalties across selected competitions.")

with st.sidebar:
    st.header("Settings")
    api_key = st.text_input(
        "API-Football key",
        value=st.secrets.get("API_FOOTBALL_KEY", os.getenv("API_FOOTBALL_KEY", "")),
        type="password",
        help="Your key is used only for API requests. Do not share it in chat or commit it to a public repository.",
    )
    default_names = [
        "England - Premier League", "England - Championship",
        "England - League One", "England - League Two",
        "Spain - La Liga", "Germany - Bundesliga", "Italy - Serie A",
        "France - Ligue 1", "UEFA - Champions League",
        "UEFA - Europa League", "UEFA - Conference League",
    ]
    selected = st.multiselect(
        "Competitions to monitor",
        list(LEAGUES.keys()),
        default=default_names,
    )
    period = st.radio("Report period", ["Today", "Last 7 days", "Custom"], index=0)
    today = date.today()
    if period == "Today":
        start_day = end_day = today
    elif period == "Last 7 days":
        start_day, end_day = today - timedelta(days=6), today
    else:
        start_day = st.date_input("From", today - timedelta(days=6))
        end_day = st.date_input("To", today)
    scan = st.button("Scan / refresh matches", type="primary", use_container_width=True)

if start_day > end_day:
    st.error("The start date must be on or before the end date.")
    st.stop()

if scan:
    if not api_key:
        st.error("Add your API-Football key in the sidebar.")
    elif not selected:
        st.error("Select at least one competition.")
    else:
        bar = st.progress(0)
        with st.spinner("Checking fixtures and match events..."):
            records, errors = scan_period(api_key, selected, start_day, end_day, bar)
        con = db()
        for row in records:
            con.execute("""
                INSERT OR REPLACE INTO missed_penalties
                (fixture_id,event_key,match_date,league,home_team,away_team,score,minute,player,team,detail)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (
                row["fixture_id"], row["event_key"], row["date"], row["competition"],
                row["match"].split(" vs ")[0], row["match"].split(" vs ")[-1],
                row["score"], row["minute"], row["player"], row["team"], row["event_detail"]
            ))
        con.commit()
        con.close()
        st.session_state["last_scan_errors"] = errors
        st.success(f"Scan complete. Found {len(records)} missed-penalty event(s).")

con = db()
df = pd.read_sql_query(
    """SELECT match_date AS Date, league AS Competition,
       home_team || ' vs ' || away_team AS Match, score AS Score,
       minute AS Minute, player AS Player, team AS Team, detail AS Event
       FROM missed_penalties WHERE match_date BETWEEN ? AND ?
       ORDER BY match_date DESC, fixture_id DESC""",
    con, params=(start_day.isoformat(), end_day.isoformat())
)
con.close()

c1, c2, c3 = st.columns(3)
c1.metric("Missed penalties", len(df))
c2.metric("Competitions represented", df["Competition"].nunique() if not df.empty else 0)
c3.metric("Players represented", df["Player"].nunique() if not df.empty else 0)

st.subheader(f"{period} report")
if df.empty:
    st.info("No missed penalties are stored for this date range yet. Select competitions and press Scan / refresh matches.")
else:
    st.dataframe(df, use_container_width=True, hide_index=True)
    st.download_button(
        "Download report as CSV",
        df.to_csv(index=False).encode("utf-8"),
        file_name=f"missed_penalties_{start_day}_{end_day}.csv",
        mime="text/csv",
    )
    st.subheader("Breakdown by competition")
    st.dataframe(
        df.groupby("Competition").size().reset_index(name="Missed penalties").sort_values(
            "Missed penalties", ascending=False
        ),
        use_container_width=True,
        hide_index=True,
    )

if st.session_state.get("last_scan_errors"):
    with st.expander("Scan warnings"):
        st.write("Some competitions/dates could not be checked. This can happen if your API plan does not cover a league or the provider temporarily fails.")
        for error in st.session_state["last_scan_errors"]:
            st.write(f"- {error}")

st.caption(
    "Coverage and event detail depend on your API-Football subscription and provider data. "
    "A missed-penalty event may be labelled simply as 'Missed Penalty'; saved/off-target/post detail "
    "is not guaranteed. Check important records against the match report."
)
