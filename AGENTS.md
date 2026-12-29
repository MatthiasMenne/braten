# AGENTS.md

## Layout and entrypoints

- `braten.py` is the whole app: pure chart/ETA math plus the NiceGUI page registered at `/` and `/braten`.
- `deploy.py` is the production launcher. Importing `braten` registers the pages; it reads `HOST`, `PORT`, `STORAGE_SECRET`, and `ON_AIR` (default `1`; set `0`/`false`/`off` to disable).
- `minimal.py` is an unrelated scratch NiceGUI script; not imported by the app or tests.
- No linter/formatter/typecheck config. Only runtime dependency is `nicegui==4.2.0` (`requirements.txt`).

## Commands

- Run all tests: `python -m pytest` (from repo root; `pytest.ini` sets `asyncio_mode = auto`).
- Run one test: `python -m pytest test_braten.py::test_name` or `-k '<substring>'`.
- Run the app locally: `python braten.py`; production-style: `python deploy.py`.

## Testing conventions (read before changing UI)

- UI tests use NiceGUI's `user_simulation(main_file=APP_FILE)`; `braten.py` must keep its `if __name__ in {'__main__', '__mp_main__'}: ui.run(...)` guard.
- Tests locate controls by visible German labels/button text (`add new`, `reset`, `Zieltemperatur Braten`, etc.) and by `.mark(...)` names (`target-temp-roast`, `target-eta-label`, `eta-value`, `delete-entry-{index}`). Preserve exact strings and markers when editing the UI.
- `app.storage.user` requires a request context. Outside requests (in tests), use the `current_user_storage()` helper from `test_braten.py`; `isolated_storage` redirects NiceGUI storage to `tmp_path`.
- Chart refreshes are asynchronous; assert on refreshed chart state with `wait_for_chart(...)` rather than immediately after a click/value change.
- Pure logic (`build_chart_options`, `fit_roast_curve`, `predict_target_time`, `time_target_temp_roast_reached`) takes an optional `now` to stay deterministic; new time-dependent logic should do the same. `test_braten.py` encodes the chart timeline, fit, ETA, and validation rules.

## App behavior to preserve

- Entries are persisted in `app.storage.user['braten_entries']` as `{time, roast_temp, oven_temperature}` dicts, sorted by `HH:mm`.
- The "Testkurve anzeigen" demo switch uses `sample_entries()` in memory only; it must never write to user storage. Adding an entry turns the demo off.
- ETA/fit requires at least 3 entries, all roast temps below the latest oven temp, and an increasing trend; otherwise ETA is `''` and no fit series/markLine is drawn.
