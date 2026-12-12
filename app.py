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

# Keep the original competitions available as a fallback and quick-start list.
LEAGUES = {
    "England - Premier League": 39,
    "England - Championship": 40,
    "England - League One": 41,
    "England - League Two": 42,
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



def send_telegram_alert(record, bot_token=None, chat_id=None):
    """Send one newly discovered missed-penalty alert; returns (sent, reason)."""
    bot_token = (bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id = (chat_id or os.getenv("TELEGRAM_CHAT_ID", "")).strip()
    if not bot_token or not chat_id:
        return False, "Telegram credentials are not configured"
    text = (
        "⚽ *PENALTY WATCH — MISSED PENALTY*\n\n"
        f"*Player:* {record.get('player', 'Unknown')}\n"
        f"*Team:* {record.get('team', 'Unknown')}\n"
        f"*Match:* {record.get('match', 'Unknown match')}\n"
        f"*Score:* {record.get('score', 'Unknown')}\n"
        f"*Minute:* {record.get('minute', 'Unknown')}\n"
        f"*Competition:* {record.get('competition', 'Unknown')}\n"
        f"*Date:* {record.get('date', 'Unknown')}"
    )
    response = requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(str(payload))
    return True, "sent"


def season_for(day):
    return day.year if day.month >= 7 else day.year - 1


def discover_leagues(api_key, season):
    """Load all competitions exposed by the account for the requested season."""
    rows, _ = api_get("leagues", {"season": season}, api_key)
    discovered = {}
    for item in rows:
        league = item.get("league") or {}
        country = (item.get("country") or {}).get("name") or "International"
        league_id = league.get("id")
        league_name = league.get("name")
        if not league_id or not league_name:
            continue
        # Include type to distinguish similarly named competitions.
        league_type = league.get("type") or "Competition"
        label = f"{country} - {league_name} ({league_type})"
        discovered[label] = {
            "id": int(league_id),
            "country": country,
            "name": league_name,
            "type": league_type,
        }
    return discovered


def scan_period(api_key, selected_leagues, start_day, end_day, progress):
    found, errors = [], []
    days = [start_day + timedelta(days=i) for i in range((end_day - start_day).days + 1)]
    total = max(1, len(days) * len(selected_leagues))
    done = 0

    for league_label, league_info in selected_leagues.items():
        for day in days:
            try:
                fixtures, _ = api_get(
                    "fixtures",
                    {
                        "date": day.isoformat(),
                        "league": league_info["id"],
                        "season": season_for(day),
                        "timezone": "Europe/London",
                    },
                    api_key,
                )
                for fixture in fixtures:
                    fixture_id = fixture["fixture"]["id"]
                    status = fixture["fixture"]["status"]["short"]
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
                        if "missed penalty" not in combined or "shootout" in combined:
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
                            "competition": league_label,
                            "match": f'{teams["home"]["name"]} vs {teams["away"]["name"]}',
                            "score": score,
                            "minute": minute_text,
                            "player": player,
                            "team": team,
                            "event_detail": detail,
                        })
            except Exception as exc:
                errors.append(f"{league_label} | {day.isoformat()}: {exc}")
            done += 1
            progress.progress(done / total)
    return found, errors


st.set_page_config(page_title="Penalty Watch", page_icon="⚽", layout="wide")
st.title("⚽ Penalty Watch")
st.caption("Daily and weekly tracker for missed in-match penalties across countries and divisions.")

with st.sidebar:
    st.header("Settings")
    st.caption("Telegram alerts are enabled when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are configured in your deployment secrets.")
    telegram_token = st.secrets.get("TELEGRAM_BOT_TOKEN", os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat = st.secrets.get("TELEGRAM_CHAT_ID", os.getenv("TELEGRAM_CHAT_ID", ""))
    if telegram_token and telegram_chat:
        st.success("Telegram notifications configured")
        if st.button("Send Telegram test alert", use_container_width=True):
            try:
                send_telegram_alert({"player":"Test notification", "team":"Penalty Watch", "match":"Notification test", "score":"-", "minute":"-", "competition":"Setup test", "date":date.today().isoformat()}, telegram_token, telegram_chat)
                st.success("Test message sent. Check your Telegram chat.")
            except Exception as exc:
                st.error(f"Telegram test failed: {exc}")
    else:
        st.info("Telegram alerts not configured yet. Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to your app secrets.")
    api_key = st.text_input(
        "API-Football key",
        value=st.secrets.get("API_FOOTBALL_KEY", os.getenv("API_FOOTBALL_KEY", "")),
        type="password",
        help="Your key is used only for API requests. Do not share it or commit it to a public repository.",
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

    st.divider()
    st.subheader("Competition discovery")
    discovery_season = season_for(start_day)
    st.caption(f"Discover competitions available to your API-Football account for season {discovery_season}.")
    if st.button("Load available countries and leagues", use_container_width=True):
        if not api_key:
            st.error("Add your API-Football key first.")
        else:
            try:
                with st.spinner("Loading competitions from API-Football..."):
                    st.session_state["available_leagues"] = discover_leagues(api_key, discovery_season)
                    st.session_state["league_season"] = discovery_season
                st.success(f"Loaded {len(st.session_state['available_leagues'])} competitions.")
            except Exception as exc:
                st.error(f"Could not load competitions: {exc}")

    available = st.session_state.get("available_leagues", {})
    if available and st.session_state.get("league_season") != discovery_season:
        st.warning("The selected date range starts in a different season. Reload competitions for the new season.")
    if available:
        countries = sorted({v["country"] for v in available.values()})
        default_countries = [c for c in ["England", "Scotland", "Spain", "Germany", "Italy", "France", "Netherlands", "Portugal", "Belgium", "Turkey"] if c in countries]
        selected_countries = st.multiselect(
            "Countries / regions",
            countries,
            default=default_countries or countries[:10],
        )
        country_leagues = {
            label: info for label, info in available.items()
            if info["country"] in selected_countries
        }
        selected_labels = st.multiselect(
            "Competitions to monitor",
            options=list(country_leagues.keys()),
            default=[label for label, info in country_leagues.items() if info["name"] in {
                "Premier League", "Championship", "League One", "League Two",
                "La Liga", "Bundesliga", "Serie A", "Ligue 1", "Eredivisie",
            }],
            help="The list includes every competition returned for the selected countries, including lower divisions when your API account provides them.",
        )
        selected = {label: country_leagues[label] for label in selected_labels}

        st.divider()
        st.caption("Daily automation")
        if st.button("Save selected competitions for daily scanning", use_container_width=True):
            import json
            config = {
                "season": discovery_season,
                "competitions": [
                    {"label": label, **info} for label, info in selected.items()
                ],
            }
            config_path = APP_DIR / "monitored_leagues.json"
            config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
            st.success(f"Saved {len(selected)} competitions to monitored_leagues.json. Add this file to your GitHub repository to enable the scheduled scanner.")
    else:
        st.info("Load competitions to choose from the full country and division list. The original competitions remain available below.")
        selected_names = st.multiselect(
            "Original competition list",
            list(LEAGUES.keys()),
            default=[
                "England - Premier League", "England - Championship",
                "England - League One", "England - League Two",
                "Spain - La Liga", "Germany - Bundesliga", "Italy - Serie A",
                "France - Ligue 1", "UEFA - Champions League",
                "UEFA - Europa League", "UEFA - Conference League",
            ],
        )
        selected = {
            name: {"id": LEAGUES[name], "country": name.split(" - ")[0], "name": name, "type": "League"}
            for name in selected_names
        }

    scan = st.button("Scan / refresh matches", type="primary", use_container_width=True)

if start_day > end_day:
    st.error("The start date must be on or before the end date.")
    st.stop()

if (end_day - start_day).days > 30:
    st.warning("Long date ranges across many competitions can use a large number of API requests. Consider scanning in shorter date ranges.")

if scan:
    if not api_key:
        st.error("Add your API-Football key in the sidebar.")
    elif not selected:
        st.error("Select at least one competition.")
    elif available and st.session_state.get("league_season") != season_for(start_day):
        st.error("Reload the competition list for the season selected by your start date, then scan again.")
    else:
        bar = st.progress(0)
        with st.spinner("Checking fixtures and match events..."):
            records, errors = scan_period(api_key, selected, start_day, end_day, bar)
        con = db()
        new_records = []
        for row in records:
            home, away = row["match"].split(" vs ", 1)
            cursor = con.execute(
                """INSERT OR IGNORE INTO missed_penalties
                (fixture_id,event_key,match_date,league,home_team,away_team,score,minute,player,team,detail)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (row["fixture_id"], row["event_key"], row["date"], row["competition"],
                 home, away, row["score"], row["minute"], row["player"], row["team"], row["event_detail"]),
            )
            if cursor.rowcount == 1:
                new_records.append(row)
        con.commit()
        con.close()
        telegram_sent = 0
        telegram_errors = []
        for row in new_records:
            try:
                sent, reason = send_telegram_alert(row)
                telegram_sent += int(sent)
            except Exception as exc:
                telegram_errors.append(str(exc))
        st.session_state["last_scan_errors"] = errors
        st.success(f"Scan complete. Found {len(records)} event(s), including {len(new_records)} newly saved. Telegram alerts sent: {telegram_sent}.")
        if telegram_errors:
            st.warning("Some Telegram alerts could not be sent: " + "; ".join(telegram_errors))

con = db()
df = pd.read_sql_query(
    """SELECT match_date AS Date, league AS Competition,
       home_team || ' vs ' || away_team AS Match, score AS Score,
       minute AS Minute, player AS Player, team AS Team, detail AS Event
       FROM missed_penalties WHERE match_date BETWEEN ? AND ?
       ORDER BY match_date DESC, fixture_id DESC""",
    con,
    params=(start_day.isoformat(), end_day.isoformat()),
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
    "Competition availability and event detail depend on your API-Football subscription and provider data. "
    "A missed-penalty event may be labelled simply as 'Missed Penalty'; saved/off-target/post detail "
    "is not guaranteed. Check important records against the match report."
)
