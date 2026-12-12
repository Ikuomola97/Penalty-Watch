"""Daily Penalty Watch scanner for GitHub Actions or another scheduled runner."""
import json
import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).parent
DB_PATH = ROOT / "penalty_watch.db"
CONFIG_PATH = ROOT / "monitored_leagues.json"
BASE_URL = "https://v3.football.api-sports.io"


def api_get(path, params, api_key):
    response = requests.get(
        f"{BASE_URL}/{path}",
        headers={"x-apisports-key": api_key},
        params=params,
        timeout=40,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise RuntimeError(str(payload["errors"]))
    return payload.get("response", [])



def send_telegram_alert(record):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram not configured; skipping notification.")
        return False
    message = (
        "⚽ *PENALTY WATCH — MISSED PENALTY*\n\n"
        f"*Player:* {record['player']}\n*Team:* {record['team']}\n"
        f"*Match:* {record['home']} vs {record['away']}\n*Score:* {record['score']}\n"
        f"*Minute:* {record['minute']}\n*Competition:* {record['competition']}\n"
        f"*Date:* {record['date']}"
    )
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message, "parse_mode": "Markdown"},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(str(payload))
    return True


def season_for(day):
    return day.year if day.month >= 7 else day.year - 1


def ensure_db(con):
    con.execute("""CREATE TABLE IF NOT EXISTS missed_penalties (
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
    )""")


def scan_day(api_key, competitions, day, con):
    total_found = 0
    new_records = []
    errors = []
    for comp in competitions:
        label = comp["label"]
        league_id = int(comp["id"])
        try:
            fixtures = api_get("fixtures", {
                "date": day.isoformat(),
                "league": league_id,
                "season": season_for(day),
                "timezone": "Europe/London",
            }, api_key)
            for fixture in fixtures:
                status = fixture["fixture"]["status"]["short"]
                if status in {"NS", "PST", "CANC", "ABD", "TBD"}:
                    continue
                fixture_id = fixture["fixture"]["id"]
                events = api_get("fixtures/events", {"fixture": fixture_id}, api_key)
                teams = fixture["teams"]
                goals = fixture.get("goals") or {}
                score = f'{goals.get("home")}-{goals.get("away")}'
                for idx, event in enumerate(events):
                    detail = str(event.get("detail") or "")
                    event_type = str(event.get("type") or "")
                    combined = f"{event_type} {detail}".lower()
                    if "missed penalty" not in combined or "shootout" in combined:
                        continue
                    player = (event.get("player") or {}).get("name") or "Unknown"
                    team = (event.get("team") or {}).get("name") or "Unknown"
                    tm = event.get("time") or {}
                    minute = tm.get("elapsed")
                    extra = tm.get("extra")
                    minute_text = f"{minute}'" if minute is not None else "Minute unknown"
                    if extra:
                        minute_text = f"{minute}+{extra}'"
                    cursor = con.execute("""INSERT OR IGNORE INTO missed_penalties
                        (fixture_id,event_key,match_date,league,home_team,away_team,score,minute,player,team,detail)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (
                        fixture_id, f"{idx}:{minute}:{player}", day.isoformat(), label,
                        teams["home"]["name"], teams["away"]["name"], score,
                        minute_text, player, team, detail,
                    ))
                    total_found += 1
                    if cursor.rowcount == 1:
                        new_records.append({
                            "player": player, "team": team, "home": teams["home"]["name"],
                            "away": teams["away"]["name"], "score": score, "minute": minute_text,
                            "competition": label, "date": day.isoformat(),
                        })
        except Exception as exc:
            errors.append(f"{label} | {day.isoformat()}: {exc}")
    con.commit()
    sent = 0
    for record in new_records:
        try:
            sent += int(send_telegram_alert(record))
        except Exception as exc:
            errors.append(f"Telegram alert for {record['player']} ({record['competition']}): {exc}")
    print(f"New events: {len(new_records)}; Telegram alerts sent: {sent}.")
    return total_found, errors


def main():
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        raise SystemExit("Missing API_FOOTBALL_KEY environment secret.")
    if not CONFIG_PATH.exists():
        raise SystemExit("monitored_leagues.json is missing. Save selected competitions in the app and commit the file.")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    competitions = config.get("competitions", [])
    if not competitions:
        raise SystemExit("No competitions are saved in monitored_leagues.json.")

    con = sqlite3.connect(DB_PATH)
    ensure_db(con)
    # Recheck the previous two completed days to catch delayed provider updates.
    run_days = [date.today() - timedelta(days=2), date.today() - timedelta(days=1)]
    total = 0
    all_errors = []
    for day in run_days:
        count, errors = scan_day(api_key, competitions, day, con)
        total += count
        all_errors.extend(errors)
    con.close()
    print(f"Daily scan finished. {total} missed-penalty event(s) found/updated across {len(competitions)} competitions.")
    if all_errors:
        print("Warnings:")
        for error in all_errors:
            print(f"- {error}")


if __name__ == "__main__":
    main()
