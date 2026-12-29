"""Production launcher for the Braten NiceGUI app."""

from __future__ import annotations

import os

from nicegui import ui

import braten  # noqa: F401  # importing registers the app's pages

DEFAULT_STORAGE_SECRET = 'b5ae7aa096e6765e8746e858c59241cf'


def _on_air_setting() -> str | bool | None:
    value = os.environ.get('ON_AIR', '1').strip()
    if value.lower() in {'0', 'false', 'no', 'off', ''}:
        return None
    if value.lower() in {'1', 'true', 'yes', 'on'}:
        return True
    return value


if __name__ == '__main__':
    ui.run(
        host=os.environ.get('HOST', '0.0.0.0'),
        port=int(os.environ.get('PORT', '8080')),
        title='Braten',
        reload=False,
        show=False,
        storage_secret=os.environ.get('STORAGE_SECRET', DEFAULT_STORAGE_SECRET),
        on_air=_on_air_setting(),
    )
