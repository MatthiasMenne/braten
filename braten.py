"""Braten: NiceGUI app to track roast and oven temperatures over time."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from math import exp, log
from typing import Any

from nicegui import app, ui

ENTRIES_KEY = 'braten_entries'
TIME_FORMAT = '%H:%M'
CHART_WINDOW = timedelta(hours=3)
TARGET_TIME_MARGIN = timedelta(minutes=30)

TARGET_MIN = 40
TARGET_MAX = 90
DEFAULT_TARGET_TEMP = 80
DEFAULT_ROAST_TEMP = 65

COLOR_ROAST = '#1565c0'
COLOR_OVEN = 'red'
COLOR_FIT = '#6a1b9a'
COLOR_TARGET = '#2e7d32'

SERIES_ROAST = 'Bratentemperatur'
SERIES_OVEN = 'Ofentemperatur'
SERIES_FIT = 'Exponentieller Fit'

_TIME_PATTERN = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def sample_entries() -> list[dict[str, Any]]:
    """Return a three-hour sample roast curve (17:00 to 20:00 local time)."""
    times = ['17:00', '17:30', '18:00', '18:30', '19:00', '19:30', '20:00']
    roast_temps = [70, 72, 75, 78, 82, 86, 90]
    return [
        {'time': time, 'roast_temp': roast_temp, 'oven_temperature': 100}
        for time, roast_temp in zip(times, roast_temps, strict=True)
    ]


def get_entries() -> list[dict[str, Any]]:
    """Read the stored entries from app.storage.user."""
    raw = app.storage.user.get(ENTRIES_KEY, [])
    entries: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return entries
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            time = str(item['time'])[:5]
            roast_temp = int(item['roast_temp'])
            oven_temperature = int(item['oven_temperature'])
        except (KeyError, TypeError, ValueError):
            continue
        if _TIME_PATTERN.match(time):
            entries.append({
                'time': time,
                'roast_temp': roast_temp,
                'oven_temperature': oven_temperature,
            })
    entries.sort(key=lambda entry: entry['time'])
    return entries


def default_roast_temp() -> int:
    """Return the initial roast temperature based on stored entries."""
    raw = app.storage.user.get(ENTRIES_KEY, [])
    if isinstance(raw, list) and raw:
        last = raw[-1]
        if isinstance(last, dict):
            try:
                return int(last['roast_temp'])
            except (KeyError, TypeError, ValueError):
                pass
    return DEFAULT_ROAST_TEMP


def _to_millis(value: datetime) -> int:
    return int(value.timestamp() * 1000)


def _dated_entries(entries: list[dict[str, Any]], day: Any) -> list[tuple[datetime, dict[str, Any]]]:
    return [
        (datetime.combine(day, datetime.strptime(entry['time'], TIME_FORMAT).time()), entry)
        for entry in sorted(entries, key=lambda entry: entry['time'])
    ]


def fit_roast_curve(entries: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any] | None:
    """Fit ``roast_temp(t) = oven_temp - exp(intercept - k * t)`` by linear regression.

    The fit requires at least three entries, all roast temperatures strictly below the
    (latest) oven temperature and an increasing trend (``k > 0``). ``t`` is measured in
    minutes since the first entry. Returns ``None`` if no valid fit is possible.
    """
    if len(entries) < 3:
        return None
    reference = now or datetime.now()
    dated = _dated_entries(entries, reference.date())
    if len(dated) < 3:
        return None

    oven_temperature = float(dated[-1][1]['oven_temperature'])
    t0 = dated[0][0]
    xs = [(when - t0).total_seconds() / 60.0 for when, _ in dated]
    gaps = [oven_temperature - float(entry['roast_temp']) for _, entry in dated]
    if any(gap <= 0 for gap in gaps):
        return None

    ys = [log(gap) for gap in gaps]
    count = len(xs)
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    sxx = sum((x - mean_x) ** 2 for x in xs)
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    if sxx <= 0:
        return None

    slope = sxy / sxx
    k = -slope
    if k <= 0:
        return None
    intercept = mean_y - slope * mean_x

    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys, strict=True))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0

    return {
        'oven_temperature': oven_temperature,
        't0': t0,
        'intercept': intercept,
        'k': k,  # per minute
        'r_squared': r_squared,
    }


def fitted_temperature(fit: dict[str, Any], when: datetime) -> float:
    """Evaluate the fitted exponential curve at a given time."""
    minutes = (when - fit['t0']).total_seconds() / 60.0
    return fit['oven_temperature'] - exp(fit['intercept'] - fit['k'] * minutes)


def predict_target_time(
    entries: list[dict[str, Any]],
    target_temp: float | None,
    now: datetime | None = None,
) -> datetime | None:
    """Extrapolate when ``roast_temp`` reaches ``target_temp`` using the fitted curve."""
    if target_temp is None or len(entries) < 3:
        return None
    fit = fit_roast_curve(entries, now=now)
    if fit is None:
        return None
    target_gap = fit['oven_temperature'] - float(target_temp)
    if target_gap <= 0:
        return None
    minutes = (fit['intercept'] - log(target_gap)) / fit['k']
    return fit['t0'] + timedelta(minutes=minutes)


def time_target_temp_roast_reached(
    entries: list[dict[str, Any]],
    target_temp: float | None,
    now: datetime | None = None,
) -> str:
    """Return the extrapolated target time as ``HH:mm`` or ``''`` if not predictable.

    With fewer than three entries the result is always an empty string.
    """
    if target_temp is None or len(entries) < 3:
        return ''
    when = predict_target_time(entries, target_temp, now=now)
    if when is None:
        return ''
    return (when + timedelta(seconds=30)).strftime(TIME_FORMAT)


def build_chart_options(
    entries: list[dict[str, Any]],
    target_temp: float | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the ECharts options for the temperature chart.

    The x-axis starts at the local time of the first entry (or the current local time
    if there are no entries). It ends 30 minutes after the extrapolated target time
    ``time_target_temp_roast_reached`` if available, otherwise 3 hours after the start.
    With at least three valid entries an exponential fit is added and the extrapolated
    target time is marked as a vertical line.
    """
    reference = now or datetime.now()
    dated = _dated_entries(entries, reference.date())

    roast_data = [[_to_millis(when), int(entry['roast_temp'])] for when, entry in dated]
    oven_data = [[_to_millis(when), int(entry['oven_temperature'])] for when, entry in dated]

    start = dated[0][0] if dated else reference

    fit = fit_roast_curve(entries, now=reference)
    eta = predict_target_time(entries, target_temp, now=reference)
    eta_text = ''
    if eta is not None:
        eta_text = (eta + timedelta(seconds=30)).strftime(TIME_FORMAT)
        end = eta + TARGET_TIME_MARGIN
    else:
        end = start + CHART_WINDOW

    roast_series: dict[str, Any] = {
        'name': SERIES_ROAST,
        'type': 'line',
        'smooth': True,
        'symbol': 'circle',
        'symbolSize': 8,
        'data': roast_data,
        'lineStyle': {'width': 3, 'color': COLOR_ROAST, 'type': 'solid'},
        'itemStyle': {'color': COLOR_ROAST},
    }
    if eta is not None:
        roast_series['markLine'] = {
            'symbol': ['none', 'none'],
            'silent': True,
            'animation': False,
            'lineStyle': {'color': COLOR_TARGET, 'width': 2, 'type': 'dashed'},
            'label': {'formatter': f'Ziel {eta_text}', 'position': 'insideEndTop'},
            'data': [{'xAxis': _to_millis(eta)}],
        }

    oven_series = {
        'name': SERIES_OVEN,
        'type': 'line',
        'step': 'end',
        'symbol': 'circle',
        'symbolSize': 6,
        'data': oven_data,
        'lineStyle': {'width': 3, 'color': COLOR_OVEN, 'type': 'solid'},
        'itemStyle': {'color': COLOR_OVEN},
    }

    series: list[dict[str, Any]] = [roast_series, oven_series]
    legend_data = [SERIES_ROAST, SERIES_OVEN]

    if fit is not None:
        start_ms = _to_millis(start)
        end_ms = _to_millis(end)
        steps = 120
        fit_data = []
        for index in range(steps + 1):
            when = start + timedelta(milliseconds=(end_ms - start_ms) * index / steps)
            fit_data.append([_to_millis(when), round(fitted_temperature(fit, when), 3)])
        series.append({
            'name': SERIES_FIT,
            'type': 'line',
            'showSymbol': False,
            'smooth': False,
            'data': fit_data,
            'lineStyle': {'width': 2, 'color': COLOR_FIT, 'type': 'dashed'},
            'itemStyle': {'color': COLOR_FIT},
        })
        legend_data.append(SERIES_FIT)

    return {
        'tooltip': {'trigger': 'axis'},
        'legend': {'data': legend_data, 'top': 0},
        'grid': {'left': 70, 'right': 30, 'top': 60, 'bottom': 50},
        'xAxis': {
            'type': 'time',
            'min': _to_millis(start),
            'max': _to_millis(end),
            'axisLabel': {'formatter': '{HH}:{mm}', 'hideOverlap': True},
        },
        'yAxis': {
            'type': 'value',
            'name': 'Temperatur (°C)',
            'scale': True,
        },
        'series': series,
    }


def _valid_time(value: Any) -> bool:
    return isinstance(value, str) and bool(_TIME_PATTERN.match(value.strip()))


@ui.page('/')
@ui.page('/braten')
def braten_page() -> None:
    ui.page_title('Braten')

    with ui.column().classes('w-full max-w-5xl mx-auto p-4 gap-4'):
        ui.label('Braten').classes('text-h4 text-weight-medium')

        # --- Target temperature (above the graphics) ---------------------------------------
        with ui.card().classes('w-full'):
            with ui.row().classes('w-full items-end gap-4'):
                target_temp_roast = ui.number(
                    'Zieltemperatur Braten',
                    value=DEFAULT_TARGET_TEMP,
                    min=TARGET_MIN,
                    max=TARGET_MAX,
                    step=1,
                    precision=0,
                    format='%d',
                    suffix='°C',
                ).classes('w-60').mark('target-temp-roast')
                target_eta_label = ui.label('').classes('text-h6 text-primary q-mb-xs').mark('target-eta-label')
                ui.space()
                ui.label('ETA').classes('text-subtitle2 text-grey-7 q-mb-xs')
                eta_value_label = ui.label('').classes('text-h6 q-mb-xs').mark('eta-value')

        # --- Chart -------------------------------------------------------------------------
        with ui.card().classes('w-full'):
            with ui.row().classes('w-full items-center no-wrap'):
                ui.label('Temperaturverlauf').classes('text-h6')
                ui.space()
                demo_switch = ui.switch('Testkurve anzeigen')

            def current_target() -> float | None:
                value = target_temp_roast.value
                return None if value is None else float(value)

            def current_entries() -> list[dict[str, Any]]:
                return sample_entries() if demo_switch.value else get_entries()

            @ui.refreshable
            def show_chart() -> None:
                show_demo = bool(demo_switch.value)
                entries = current_entries()
                ui.echart(build_chart_options(entries, target_temp=current_target())).classes('w-full h-96')
                if show_demo:
                    ui.label(
                        'Testkurve: 17:00–20:00 Uhr, Ofentemperatur 100 °C, '
                        'Bratentemperatur 70–90 °C'
                    ).classes('text-caption text-grey-7')
                elif entries:
                    ui.label(f'{len(entries)} Eintrag/Einträge gespeichert').classes('text-caption text-grey-7')
                else:
                    ui.label('Noch keine Einträge gespeichert.').classes('text-caption text-grey-7')

            def update_eta_labels() -> None:
                eta = time_target_temp_roast_reached(current_entries(), current_target())
                eta_value_label.set_text(eta)
                target_eta_label.set_text(eta)

            def refresh_views() -> None:
                update_eta_labels()
                show_chart.refresh()

            target_temp_roast.on_value_change(lambda _: refresh_views())
            demo_switch.on_value_change(lambda _: refresh_views())
            show_chart()
            update_eta_labels()

        # --- Input -------------------------------------------------------------------------
        def add_entry() -> None:
            raw_time = time.value or ''
            raw_time = raw_time.strip() if isinstance(raw_time, str) else ''
            roast_value = roast_temp.value
            oven_value = oven_temperature.value

            if not _valid_time(raw_time):
                ui.notify('Bitte eine gültige Uhrzeit im Format HH:mm eingeben.', type='negative')
                return
            if roast_value is None or oven_value is None:
                ui.notify('Bitte Braten- und Ofentemperatur eingeben.', type='negative')
                return

            entry = {
                'time': raw_time[:5],
                'roast_temp': int(round(float(roast_value))),
                'oven_temperature': int(round(float(oven_value))),
            }
            entries = get_entries()
            entries.append(entry)
            entries.sort(key=lambda item: item['time'])
            app.storage.user[ENTRIES_KEY] = entries

            if demo_switch.value:
                demo_switch.set_value(False)
            refresh_views()
            show_entries.refresh()
            ui.notify('Eintrag gespeichert.', type='positive')

        def delete_entry(index: int) -> None:
            entries = get_entries()
            if 0 <= index < len(entries):
                entries.pop(index)
                app.storage.user[ENTRIES_KEY] = entries
                refresh_views()
                show_entries.refresh()
                ui.notify('Eintrag gelöscht.', type='positive')

        def confirm_reset() -> None:
            app.storage.user[ENTRIES_KEY] = []
            reset_dialog.close()
            if demo_switch.value:
                demo_switch.set_value(False)
            refresh_views()
            show_entries.refresh()
            ui.notify('Alle Einträge wurden gelöscht.', type='info')

        with ui.card().classes('w-full'):
            ui.label('Neuer Eintrag').classes('text-h6')
            with ui.row().classes('w-full items-end gap-4'):
                oven_temperature = ui.number(
                    'Ofentemperatur', value=100, step=1, precision=0, format='%d', suffix='°C'
                ).classes('w-44')
                time = ui.time_input(
                    'Uhrzeit', value=datetime.now().strftime(TIME_FORMAT)
                ).classes('w-40')
                time.picker.props('format24h')
                roast_temp = ui.number(
                    'Bratentemperatur', value=default_roast_temp(), step=1, precision=0, format='%d', suffix='°C'
                ).classes('w-48')
                ui.space()
                ui.button('Eintrag hinzufügen', on_click=add_entry).props('color=primary')

        reset_dialog = ui.dialog()
        with reset_dialog, ui.card():
            ui.label('Wirklich alle Einträge löschen?').classes('text-h6')
            ui.label('Alle gespeicherten Messwerte werden unwiderruflich entfernt.')
            with ui.row().classes('w-full justify-end'):
                ui.button('Abbrechen', on_click=reset_dialog.close).props('flat')
                ui.button('Löschen', on_click=confirm_reset).props('color=negative')

        # --- Stored entries ----------------------------------------------------------------
        with ui.card().classes('w-full'):
            ui.label('Gespeicherte Einträge').classes('text-h6')

            @ui.refreshable
            def show_entries() -> None:
                entries = get_entries()
                if not entries:
                    ui.label('Noch keine Einträge gespeichert.').classes('text-grey-7')
                    return
                with ui.column().classes('w-full gap-1'):
                    with ui.row().classes('w-full items-center gap-3 px-2 text-caption text-grey-7'):
                        ui.label('Uhrzeit').classes('w-24')
                        ui.label('Bratentemp. (°C)').classes('flex-1 text-right')
                        ui.label('Ofentemp. (°C)').classes('flex-1 text-right')
                        ui.label('').classes('w-10')
                    for index, entry in enumerate(entries):
                        with ui.row().classes('w-full items-center gap-3 px-2 py-1 border-b'):
                            ui.label(entry['time']).classes('w-24')
                            ui.label(str(entry['roast_temp'])).classes('flex-1 text-right')
                            ui.label(str(entry['oven_temperature'])).classes('flex-1 text-right')
                            ui.button(
                                icon='delete',
                                on_click=lambda _, row_index=index: delete_entry(row_index),
                            ).props('flat round dense color=negative aria-label="Eintrag löschen"').classes('w-10').mark(
                                f'delete-entry-{index}'
                            )

            show_entries()
            with ui.row().classes('w-full justify-end'):
                ui.button('Alle Einträge löschen', on_click=lambda: reset_dialog.open()).props('outline color=negative')


if __name__ in {'__main__', '__mp_main__'}:
    ui.run(storage_secret='b5ae7aa096e6765e8746e858c59241cf')
