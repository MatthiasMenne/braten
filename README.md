# Braten

A small [NiceGUI](https://nicegui.io/) web app for tracking roast and oven temperatures over time. Enter measurements, view them on a chart, and get an estimated time (ETA) for when the roast reaches your target temperature.

![Roast is ready at 12:10 ... about](braten_screenshot.png)

## Setup

Requires Python 3.10+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Running

Local development:

```bash
python braten.py
```

Production-style launcher:

```bash
python deploy.py
```

The app is served at `http://localhost:8080/` (also at `/braten`).

## Usage

1. **Add entries** under *Neuer Eintrag*: enter oven temperature, time (`HH:mm`), and roast temperature, then click *Eintrag hinzufügen*. Entries are stored per user (in `app.storage.user`) and sorted by time.
2. **View the chart**: the *Temperaturverlauf* chart shows roast temperature and oven temperature. Once you have at least 3 valid entries, an exponential fit curve and an ETA are shown.
3. **Set a target**: adjust *Zieltemperatur Braten* (40–90 °C). The estimated arrival time appears next to the field, in the *ETA* label, and as a dashed marker on the chart.
4. **Demo curve**: toggle *Testkurve anzeigen* to preview a sample roast curve without touching your saved entries. Adding a new entry turns the demo off.
5. **Manage entries**: delete individual rows with the trash icon, or clear everything with *Alle Einträge löschen* (confirmation required).

An ETA/fit is only computed when there are at least 3 entries, every roast temperature is below the latest oven temperature, and the roast temperature is rising.

