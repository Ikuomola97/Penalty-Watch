PENALTY WATCH - DAILY AUTOMATIC SCANNING

Files in this upgrade:
- app.py: updated Streamlit dashboard with a button to save the chosen competitions.
- daily_scan.py: scans the previous two completed days and updates the same SQLite database.
- .github/workflows/daily-penalty-scan.yml: GitHub Actions schedule (06:15 UTC daily) plus manual run.

SETUP
1. Replace your current app.py with this app.py. Keep your existing penalty_watch.db.
2. Run the app, load available countries/leagues, select the competitions you want, then click
   "Save selected competitions for daily scanning".
3. Put app.py, daily_scan.py, monitored_leagues.json and the .github/workflows folder in the
   root of your GitHub repository. Keep the repository PRIVATE because it contains application
   data and the SQLite history.
4. In GitHub, open Settings > Secrets and variables > Actions > New repository secret.
   Name it API_FOOTBALL_KEY and paste your API-Football key as the value.
5. Ensure GitHub Actions is enabled for the repository. The workflow runs daily at 06:15 UTC.
   You can also run it manually from Actions > Daily Penalty Watch scan > Run workflow.
6. Commit your existing penalty_watch.db to the private repository once if you want the
   dashboard's existing history to be the starting point for scheduled scans.

IMPORTANT
- GitHub scheduled workflows are not guaranteed to start at the exact minute; GitHub may delay them.
- The workflow commits the updated SQLite database back to the repository. Do not use a public repo.
- If the Streamlit app is deployed on a separate host, that host must read the same updated
  penalty_watch.db (or you must sync it there); GitHub's copy does not automatically update a
  separate hosting provider's filesystem.
- API-Football plan limits, competition event coverage and request quotas still apply.
- The daily job scans two days (the day before yesterday and yesterday) to catch delayed updates.


TELEGRAM INSTANT ALERTS
1. In Telegram, open a chat with @BotFather and send /newbot. Follow the prompts and copy the bot token. Keep it private.
2. Open your new bot in Telegram and press Start (or send /start).
3. Obtain your chat ID by opening this URL in a browser, replacing YOUR_TOKEN with your bot token:
   https://api.telegram.org/botYOUR_TOKEN/getUpdates
   Find the chat.id number in the response. For a group, add the bot to the group and send a message there first.
4. In GitHub, open Settings > Secrets and variables > Actions and add two repository secrets:
   TELEGRAM_BOT_TOKEN = your BotFather token
   TELEGRAM_CHAT_ID = your chat ID
5. For the Streamlit dashboard, also add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to the app's secrets configuration (for Streamlit Community Cloud: app > Settings > Secrets).
6. Restart/redeploy the dashboard. In the sidebar, click Send Telegram test alert.

Only newly inserted missed-penalty events trigger alerts. Re-running a scan will not resend alerts for records already in the database. Telegram is optional; scanning still works without these two secrets.
