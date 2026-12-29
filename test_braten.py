"""Tests for the Braten NiceGUI app."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from nicegui import app, ui
from nicegui.storage import Storage, request_contextvar
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

import braten

APP_FILE = Path(__file__).with_name('braten.py')
HH_MM_PATTERN = re.compile(r'^\d{2}:\d{2}$')


@contextmanager
def current_user_storage() -> Iterator[Any]:
    """Access app.storage.user for the one simulated user outside of a request."""
    session_ids = list(app.storage._users)  # noqa: SLF001
    assert len(session_ids) == 1, 'expected exactly one simulated user session'
    token = request_contextvar.set(SimpleNamespace(session={'id': session_ids[0]}))
    try:
        yield app.storage.user
    finally:
        request_contextvar.reset(token)


def set_value(user: User, label: str, value: Any) -> None:
    """Set the value of the single input element found by its label."""
    with user:
        elements = user.find(label).elements
        assert len(elements) == 1, f'expected one element labelled {label!r}, got {len(elements)}'
        next(iter(elements)).value = value


def marker_element(user: User, marker: str) -> Any:
    elements = user.find(marker=marker).elements
    assert len(elements) == 1, f'expected exactly one element with marker {marker!r}, got {len(elements)}'
    return next(iter(elements))


def series_by_name(options: dict[str, Any], name: str) -> dict[str, Any]:
    return next(series for series in options['series'] if series['name'] == name)


async def wait_for_chart(user: User, condition: Callable[[dict[str, Any]], bool], timeout: float = 2.0) -> Any:
    """Wait until the refreshed chart options satisfy the given condition."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        elements = user.find(kind=ui.echart).elements
        if len(elements) == 1:
            chart = next(iter(elements))
            try:
                if condition(chart.options):
                    return chart
            except (KeyError, StopIteration, TypeError):
                pass
        if loop.time() > deadline:
            raise AssertionError('chart did not reach the expected state in time')
        await asyncio.sleep(0.02)


async def add_entry_via_ui(user: User, time_value: str, roast_temp: int, oven_temperature: int) -> None:
    set_value(user, 'Ofentemperatur', oven_temperature)
    set_value(user, 'Uhrzeit', time_value)
    set_value(user, 'Bratentemperatur', roast_temp)
    user.find('add new').click()
    await user.should_see('Eintrag gespeichert.')


@pytest.fixture
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep user storage files of the simulated app out of the project directory."""
    monkeypatch.setattr(Storage, 'path', tmp_path)


async def test_add_new_stores_entry_in_user_storage(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')
        await user.should_see('Braten')

        await add_entry_via_ui(user, '17:30', roast_temp=72, oven_temperature=180)
        with current_user_storage() as storage:
            assert storage[braten.ENTRIES_KEY] == [
                {'time': '17:30', 'roast_temp': 72, 'oven_temperature': 180},
            ]

        # A second entry is appended and the stored entries are kept sorted by time.
        await add_entry_via_ui(user, '17:00', roast_temp=65, oven_temperature=200)
        await user.should_see('2 Eintrag/Einträge gespeichert')
        with current_user_storage() as storage:
            assert storage[braten.ENTRIES_KEY] == [
                {'time': '17:00', 'roast_temp': 65, 'oven_temperature': 200},
                {'time': '17:30', 'roast_temp': 72, 'oven_temperature': 180},
            ]


async def test_reset_asks_for_confirmation_and_clears_stored_entries(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')
        await add_entry_via_ui(user, '18:15', roast_temp=80, oven_temperature=150)

        # Cancelling the confirmation dialog keeps the entries.
        user.find('reset').click()
        await user.should_see('Wirklich alle Einträge löschen?')
        user.find('Abbrechen').click()
        with current_user_storage() as storage:
            assert len(storage[braten.ENTRIES_KEY]) == 1

        # Confirming deletes all entries from app.storage.user.
        user.find('reset').click()
        await user.should_see('Wirklich alle Einträge löschen?')
        user.find('Löschen').click()
        await user.should_see('Alle Einträge wurden gelöscht.')
        with current_user_storage() as storage:
            assert storage[braten.ENTRIES_KEY] == []
        await user.should_see('Noch keine Einträge gespeichert.')


def test_sample_curve_meets_three_hour_requirements() -> None:
    entries = braten.sample_entries()

    # Time: 17:00 to 20:00 local time, strictly increasing, exactly three hours.
    times = [datetime.strptime(entry['time'], '%H:%M') for entry in entries]
    assert times[0].strftime('%H:%M') == '17:00'
    assert times[-1].strftime('%H:%M') == '20:00'
    assert times[-1] - times[0] == timedelta(hours=3)
    assert all(later > earlier for earlier, later in zip(times, times[1:], strict=False))

    # Oven temperature is constantly 100 °C.
    assert all(entry['oven_temperature'] == 100 for entry in entries)

    # Roast temperature is an integer between 70 and 90 °C and strictly monotonically increasing.
    roast_temps = [entry['roast_temp'] for entry in entries]
    assert all(isinstance(value, int) for value in roast_temps)
    assert min(roast_temps) == 70
    assert max(roast_temps) == 90
    assert all(70 <= value <= 90 for value in roast_temps)
    assert all(later > earlier for earlier, later in zip(roast_temps, roast_temps[1:], strict=False))

    assert len(entries) >= 3


def test_chart_options_show_roast_line_and_red_step_oven_curve() -> None:
    entries = braten.sample_entries()
    now = datetime(2026, 12, 25, 12, 0)
    options = braten.build_chart_options(entries, now=now)

    assert options['xAxis']['type'] == 'time'
    assert options['xAxis']['min'] == int(datetime(2026, 12, 25, 17, 0).timestamp() * 1000)
    assert options['xAxis']['max'] == int(datetime(2026, 12, 25, 20, 0).timestamp() * 1000)
    assert options['xAxis']['max'] - options['xAxis']['min'] == 3 * 60 * 60 * 1000

    roast_series = series_by_name(options, braten.SERIES_ROAST)
    assert roast_series['type'] == 'line'
    assert [value for _, value in roast_series['data']] == [70, 72, 75, 78, 82, 86, 90]

    oven_series = series_by_name(options, braten.SERIES_OVEN)
    assert oven_series['type'] == 'line'
    assert oven_series['step'] in {'start', 'middle', 'end'}
    assert oven_series['lineStyle']['type'] == 'solid'
    assert oven_series['lineStyle']['color'] == 'red'
    assert [value for _, value in oven_series['data']] == [100] * len(entries)


async def test_sample_curve_is_presented_in_app(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')

        # Without stored entries the timeline starts at the current local time and spans 3 hours.
        initial_now_ms = int(datetime.now().timestamp() * 1000)
        initial_chart = next(iter(user.find(kind=ui.echart).elements))
        initial_x_axis = initial_chart.options['xAxis']
        assert abs(initial_x_axis['min'] - initial_now_ms) < 5000
        assert initial_x_axis['max'] - initial_x_axis['min'] == 3 * 60 * 60 * 1000

        # Without stored entries (and without the sample curve) the ETA is an empty string.
        assert marker_element(user, 'eta-value').text == ''
        assert marker_element(user, 'target-eta-label').text == ''

        user.find('Testkurve anzeigen').click()
        await user.should_see('Testkurve: 17:00–20:00 Uhr, Ofentemperatur 100 °C, Bratentemperatur 70–90 °C')

        chart = next(iter(user.find(kind=ui.echart).elements))
        options = chart.options
        roast_series = series_by_name(options, braten.SERIES_ROAST)
        oven_series = series_by_name(options, braten.SERIES_OVEN)

        assert [value for _, value in roast_series['data']] == [70, 72, 75, 78, 82, 86, 90]
        assert [value for _, value in oven_series['data']] == [100] * len(braten.sample_entries())
        assert oven_series['step'] in {'start', 'middle', 'end'}
        assert oven_series['lineStyle']['color'] == 'red'

        # The sample curve is also fitted and shows the extrapolated target time.
        fit_series = series_by_name(options, braten.SERIES_FIT)
        assert fit_series['type'] == 'line'
        fit_values = [value for _, value in fit_series['data']]
        assert len(fit_values) > 10
        assert all(later > earlier for earlier, later in zip(fit_values, fit_values[1:], strict=False))
        assert all(value < 100 for value in fit_values)

        expected_eta_text = braten.time_target_temp_roast_reached(braten.sample_entries(), 80)
        expected_eta = braten.predict_target_time(braten.sample_entries(), 80)
        assert expected_eta is not None
        assert HH_MM_PATTERN.match(expected_eta_text)
        assert marker_element(user, 'eta-value').text == expected_eta_text
        assert marker_element(user, 'target-eta-label').text == expected_eta_text
        mark_line = roast_series['markLine']
        assert mark_line['data'][0]['xAxis'] == int(expected_eta.timestamp() * 1000)
        assert options['xAxis']['min'] <= mark_line['data'][0]['xAxis'] <= options['xAxis']['max']

        # Timeline: starts at the first entry (17:00), ends 30 minutes after ETA.
        today = datetime.now().date()
        expected_start = datetime.combine(today, datetime.strptime('17:00', '%H:%M').time())
        assert options['xAxis']['min'] == int(expected_start.timestamp() * 1000)
        expected_end = expected_eta + timedelta(minutes=30)
        assert options['xAxis']['max'] == int(expected_end.timestamp() * 1000)

        # Showing the sample curve does not write anything into user storage.
        with current_user_storage() as storage:
            assert storage.get(braten.ENTRIES_KEY, []) == []

        # Turning the sample curve off shows the empty stored data again.
        user.find('Testkurve anzeigen').click()
        await user.should_see('Noch keine Einträge gespeichert.')
        assert marker_element(user, 'eta-value').text == ''
        assert marker_element(user, 'target-eta-label').text == ''
        chart = await wait_for_chart(
            user,
            lambda opts: all(series['name'] != braten.SERIES_FIT for series in opts['series']),
        )
        assert 'markLine' not in series_by_name(chart.options, braten.SERIES_ROAST)
        # No stored entries: timeline starts at the current local time again and spans 3 hours.
        off_now_ms = int(datetime.now().timestamp() * 1000)
        assert abs(chart.options['xAxis']['min'] - off_now_ms) < 5000
        assert chart.options['xAxis']['max'] - chart.options['xAxis']['min'] == 3 * 60 * 60 * 1000


async def test_target_input_range_and_default(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')
        await user.should_see('Zieltemperatur Braten')

        target_input = marker_element(user, 'target-temp-roast')
        assert target_input.min == 40
        assert target_input.max == 90
        assert target_input.value == 80

        # The target input is placed above the graphics.
        chart = next(iter(user.find(kind=ui.echart).elements))
        assert target_input.id < chart.id


async def test_eta_is_empty_with_less_than_three_stored_entries(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')

        await add_entry_via_ui(user, '17:00', roast_temp=70, oven_temperature=100)
        assert marker_element(user, 'eta-value').text == ''
        assert marker_element(user, 'target-eta-label').text == ''

        await add_entry_via_ui(user, '17:30', roast_temp=78, oven_temperature=100)
        assert marker_element(user, 'eta-value').text == ''
        assert marker_element(user, 'target-eta-label').text == ''

        chart = await wait_for_chart(
            user,
            lambda opts: len(series_by_name(opts, braten.SERIES_ROAST)['data']) == 2,
        )
        assert all(series['name'] != braten.SERIES_FIT for series in chart.options['series'])
        assert 'markLine' not in series_by_name(chart.options, braten.SERIES_ROAST)


async def test_eta_and_fit_curve_with_three_or_more_stored_entries(isolated_storage: None) -> None:
    async with user_simulation(main_file=APP_FILE) as user:
        await user.open('/braten')

        entries = [
            ('17:00', 70),
            ('17:30', 78),
            ('18:00', 84),
        ]
        for time_value, roast_temp in entries[:-1]:
            await add_entry_via_ui(user, time_value, roast_temp=roast_temp, oven_temperature=100)
        assert marker_element(user, 'eta-value').text == ''

        await add_entry_via_ui(user, entries[-1][0], roast_temp=entries[-1][1], oven_temperature=100)
        stored_entries = [
            {'time': time_value, 'roast_temp': roast_temp, 'oven_temperature': 100}
            for time_value, roast_temp in entries
        ]
        expected_eta_text = braten.time_target_temp_roast_reached(stored_entries, 80)
        expected_eta = braten.predict_target_time(stored_entries, 80)
        assert expected_eta is not None
        assert HH_MM_PATTERN.match(expected_eta_text)
        assert marker_element(user, 'eta-value').text == expected_eta_text
        assert marker_element(user, 'target-eta-label').text == expected_eta_text

        chart = await wait_for_chart(
            user,
            lambda opts: any(series['name'] == braten.SERIES_FIT for series in opts['series'])
            and 'markLine' in series_by_name(opts, braten.SERIES_ROAST),
        )
        options = chart.options
        assert series_by_name(options, braten.SERIES_FIT)['type'] == 'line'
        mark_line = series_by_name(options, braten.SERIES_ROAST)['markLine']
        assert mark_line['data'][0]['xAxis'] == int(expected_eta.timestamp() * 1000)
        assert options['xAxis']['min'] <= mark_line['data'][0]['xAxis'] <= options['xAxis']['max']

        # Changing the target temperature updates ETA and the vertical marker.
        set_value(user, 'Zieltemperatur Braten', 85)
        expected_eta_85 = braten.predict_target_time(stored_entries, 85)
        assert expected_eta_85 is not None
        expected_eta_85_text = braten.time_target_temp_roast_reached(stored_entries, 85)
        assert HH_MM_PATTERN.match(expected_eta_85_text)
        assert marker_element(user, 'eta-value').text == expected_eta_85_text
        assert marker_element(user, 'target-eta-label').text == expected_eta_85_text
        chart = await wait_for_chart(
            user,
            lambda opts: 'markLine' in series_by_name(opts, braten.SERIES_ROAST)
            and series_by_name(opts, braten.SERIES_ROAST)['markLine']['data'][0]['xAxis']
            == int(expected_eta_85.timestamp() * 1000),
        )
        mark_line = series_by_name(chart.options, braten.SERIES_ROAST)['markLine']
        assert mark_line['data'][0]['xAxis'] == int(expected_eta_85.timestamp() * 1000)


def test_exponential_fit_and_target_prediction() -> None:
    now = datetime(2026, 12, 25, 12, 0)
    entries = braten.sample_entries()

    fit = braten.fit_roast_curve(entries, now=now)
    assert fit is not None
    assert fit['oven_temperature'] == 100
    assert fit['k'] > 0
    assert fit['r_squared'] > 0.9

    fit_values = [
        braten.fitted_temperature(fit, datetime(2026, 12, 25, 17, 0) + timedelta(minutes=30 * index))
        for index in range(12)
    ]
    assert all(later > earlier for earlier, later in zip(fit_values, fit_values[1:], strict=False))
    assert all(value < 100 for value in fit_values)
    assert fit_values[-1] == pytest.approx(100, abs=15)  # approaches the oven temperature

    eta_70 = braten.predict_target_time(entries, 70, now=now)
    eta_80 = braten.predict_target_time(entries, 80, now=now)
    eta_90 = braten.predict_target_time(entries, 90, now=now)
    assert eta_70 is not None and eta_80 is not None and eta_90 is not None
    assert datetime(2026, 12, 25, 17, 0) <= eta_70 < eta_80 < eta_90

    for target in (70, 80, 90):
        text = braten.time_target_temp_roast_reached(entries, target, now=now)
        assert HH_MM_PATTERN.match(text)
        predicted = braten.predict_target_time(entries, target, now=now)
        assert predicted is not None
        assert text == (predicted + timedelta(seconds=30)).strftime('%H:%M')


def test_target_time_is_empty_for_too_few_entries_or_unreachable_target() -> None:
    now = datetime(2026, 12, 25, 12, 0)
    entries = braten.sample_entries()

    for count in (0, 1, 2):
        assert braten.time_target_temp_roast_reached(entries[:count], 80, now=now) == ''
        assert braten.predict_target_time(entries[:count], 80, now=now) is None
    assert braten.fit_roast_curve(entries[:2], now=now) is None

    # A target at or above the oven temperature can never be reached.
    assert braten.time_target_temp_roast_reached(entries, 100, now=now) == ''
    assert braten.time_target_temp_roast_reached(entries, 120, now=now) == ''
    assert braten.predict_target_time(entries, 100, now=now) is None
    assert braten.time_target_temp_roast_reached(entries, None, now=now) == ''


def test_chart_options_include_fit_curve_and_vertical_target_line() -> None:
    now = datetime(2026, 12, 25, 12, 0)
    entries = braten.sample_entries()
    options = braten.build_chart_options(entries, target_temp=80, now=now)

    fit_series = series_by_name(options, braten.SERIES_FIT)
    assert fit_series['type'] == 'line'
    assert len(fit_series['data']) > 10
    fit_values = [value for _, value in fit_series['data']]
    assert all(later > earlier for earlier, later in zip(fit_values, fit_values[1:], strict=False))
    assert all(value < 100 for value in fit_values)
    assert braten.SERIES_FIT in options['legend']['data']

    eta = braten.predict_target_time(entries, 80, now=now)
    assert eta is not None
    roast_series = series_by_name(options, braten.SERIES_ROAST)
    mark_line = roast_series['markLine']
    assert mark_line['data'] == [{'xAxis': int(eta.timestamp() * 1000)}]
    assert options['xAxis']['min'] <= int(eta.timestamp() * 1000) <= options['xAxis']['max']
    assert options['xAxis']['max'] == int((eta + timedelta(minutes=30)).timestamp() * 1000)

    # Without a target temperature the fit is still drawn, but there is no vertical marker.
    options_without_target = braten.build_chart_options(entries, now=now)
    assert braten.SERIES_FIT in options_without_target['legend']['data']
    assert 'markLine' not in series_by_name(options_without_target, braten.SERIES_ROAST)

    # With too few entries there is neither a fit nor a marker.
    options_short = braten.build_chart_options(entries[:2], target_temp=80, now=now)
    assert all(series['name'] != braten.SERIES_FIT for series in options_short['series'])
    assert 'markLine' not in series_by_name(options_short, braten.SERIES_ROAST)


def test_chart_timeline_start_and_end_rules() -> None:
    now = datetime(2026, 12, 25, 12, 34, 56)
    three_hours_ms = 3 * 60 * 60 * 1000
    first_entry_ms = int(datetime(2026, 12, 25, 17, 0).timestamp() * 1000)

    # No entries: starts at the current local time and ends 3 hours later.
    empty = braten.build_chart_options([], now=now)
    assert empty['xAxis']['min'] == int(now.timestamp() * 1000)
    assert empty['xAxis']['max'] == int(now.timestamp() * 1000) + three_hours_ms

    entries = braten.sample_entries()

    # Entries but no ETA (fewer than 3 entries): starts at first entry, ends 3 hours after start.
    two_entries = braten.build_chart_options(entries[:2], target_temp=80, now=now)
    assert two_entries['xAxis']['min'] == first_entry_ms
    assert two_entries['xAxis']['max'] == first_entry_ms + three_hours_ms
    assert 'markLine' not in series_by_name(two_entries, braten.SERIES_ROAST)

    # Entries without ETA (no target temperature): ends 3 hours after start, even if data goes beyond.
    long_entries = [
        {'time': '17:00', 'roast_temp': 70, 'oven_temperature': 100},
        {'time': '19:00', 'roast_temp': 80, 'oven_temperature': 100},
        {'time': '21:00', 'roast_temp': 88, 'oven_temperature': 100},
    ]
    no_target = braten.build_chart_options(long_entries, now=now)
    assert no_target['xAxis']['min'] == first_entry_ms
    assert no_target['xAxis']['max'] == first_entry_ms + three_hours_ms
    assert 'markLine' not in series_by_name(no_target, braten.SERIES_ROAST)

    # Entries with ETA: starts at first entry, ends 30 minutes after ETA.
    with_target = braten.build_chart_options(entries, target_temp=80, now=now)
    eta = braten.predict_target_time(entries, 80, now=now)
    assert eta is not None
    assert with_target['xAxis']['min'] == first_entry_ms
    assert with_target['xAxis']['max'] == int((eta + timedelta(minutes=30)).timestamp() * 1000)

    # The fit curve spans exactly the rendered timeline.
    fit_data = series_by_name(with_target, braten.SERIES_FIT)['data']
    assert abs(fit_data[0][0] - with_target['xAxis']['min']) <= 2
    assert abs(fit_data[-1][0] - with_target['xAxis']['max']) <= 2
