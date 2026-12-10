# Penalty Watch

A Streamlit starter dashboard that checks API-Football fixture events for in-match
`Missed Penalty` events and produces daily / rolling 7-day CSV reports.

## Run locally
1. Install Python 3.10+.
2. Run `pip install -r requirements.txt`.
3. Run `streamlit run app.py`.
4. Paste your API-Football key into the sidebar.

## Deploy on Streamlit Community Cloud
1. Upload `app.py`, `requirements.txt`, and this README to a private GitHub repository.
2. Create a Streamlit Community Cloud app pointing to `app.py`.
3. Add this secret in the app's Secrets settings:

   API_FOOTBALL_KEY = "your_key_here"

4. Deploy. Do not put the key directly in the source code.

## Notes and limitations
- League IDs are editable in `app.py`; confirm availability in your API-Football account.
- API-Football's event documentation lists `Missed Penalty` as an event detail.
- The dashboard excludes events containing "shootout" and tracks in-match penalties only.
- The app stores discovered events in a local SQLite database. On hosted free instances,
  local storage may be ephemeral; use a persistent database if you need durable history.
- The event feed may not consistently distinguish a save from a shot off target or woodwork.
  Verify important records against the provider's match centre.
- The scan makes event requests for each played fixture, so monitor your plan's request quota.
