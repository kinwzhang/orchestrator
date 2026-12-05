"""Read-only terminal view; status is loaded from disk on every refresh."""
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from orch.reporting import (
    attempt_identity,
    format_local_timestamp,
    terminal_attempt_projection,
)
from orch.store import StateStore

WATCH_COLUMNS = ("Agent", "Status", "Attempt", "Provider", "Model", "Elapsed",
                 "Last activity (local)", "Checks", "Output")


def _localize(moment: datetime) -> datetime:
    """Conversion seam: convert an aware instant to the system-local zone.

    ``astimezone`` with no argument asks the platform for the local offset
    applicable to that specific instant, so it is portable and honours daylight
    transitions. Tests may replace this function to control the boundary.
    """
    return moment.astimezone()


def format_local_activity(value) -> str:
    """Display a stored activity instant in system-local time.

    Retained as the watch-specific wrapper for compatibility; the shared
    formatter in reporting owns conversion, fallbacks and the display format.
    """
    return format_local_timestamp(value, localize=_localize)


def sanitize_cell(value) -> str:
    """Make untrusted terminal text literal and free of control sequences.

    Agent output is not markup and never reaches the console or the structured
    snapshot as Rich markup. Removing ANSI/OSC/control sequences here means the
    browser consumes the same already-safe strings as the terminal.
    """
    value = "" if value is None else str(value)
    value = re.sub(r"\x1b\][^\x07]*(?:\x07|\x1b\\)", "", value)
    value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", value)
    return "".join(c for c in value if c in "\n\t" or ord(c) >= 32 and ord(c) != 127)


def _log_tail(data: dict) -> str:
    if not data.get("log"):
        return ""
    path = Path(data["log"])
    if not path.exists():
        return ""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 2048))
            tail = stream.read().decode("utf-8", errors="replace").splitlines()[-2:]
        return "\n".join(tail)
    except OSError:
        return "Log temporarily unavailable"


def _elapsed_seconds(data: dict, projected: dict) -> object:
    """Prefer the frozen terminal duration; only a running attempt uses now."""
    duration = projected.get("duration_seconds")
    if duration is not None:
        return round(float(duration), 1)
    if projected.get("status") == "running" and data.get("started_at"):
        try:
            return round((datetime.now(UTC)
                          - datetime.fromisoformat(data["started_at"])).total_seconds(), 1)
        except ValueError:
            return ""
    return ""


def _rows(state, events: list[dict]) -> list[dict]:
    rows = []
    for name, data in state.workers.items():
        projected = terminal_attempt_projection(state, events, name)
        attempt_id = (projected or {}).get("attempt_id") or data.get("attempt_id")
        provider, model = attempt_identity(data, attempt_id)
        elapsed = (_elapsed_seconds(data, projected) if projected is not None
                   else data.get("duration_seconds", ""))
        values = [name, str((projected or {}).get("status", data.get("status", "pending"))),
                  str(data.get("attempt", 0)), provider, model, str(elapsed),
                  format_local_activity(data.get("activity")),
                  str(data.get("checks", "")), _log_tail(data)]
        rows.append({
            "logical_id": name,
            "attempt_id": attempt_id if isinstance(attempt_id, str) else None,
            "cells": [sanitize_cell(value) for value in values],
        })
    return rows


def watch_rows(store: StateStore, run_id: str) -> list[dict]:
    """Return the structured rows behind the ordinary watch table.

    This is the single row builder for the terminal table and the gateway watch
    snapshot. It is read-only: it never saves state and never appends an event.
    """
    try:
        state = store.load(run_id)
    except FileNotFoundError:
        return []
    return _rows(state, store.events(run_id))


def status_table(store: StateStore, run_id: str) -> Table:
    try:
        state = store.load(run_id)
    except FileNotFoundError:
        table = Table(title=f"{run_id}: waiting for status snapshot")
        table.add_column("Status")
        table.add_row("Run state has not been published yet")
        return table
    table = Table(title=f"{state.slug}: {state.phase} / {state.stage} / cycle {state.round}")
    for title in WATCH_COLUMNS:
        table.add_column(title)
    rows = _rows(state, store.events(run_id))
    for row in rows:
        table.add_row(*(Text(cell) for cell in row["cells"]))
    return table


def watch(store: StateStore, run_id: str, once: bool = False, interval: float = 1.0) -> None:
    console = Console()
    if once:
        console.print(status_table(store, run_id))
        return
    try:
        with Live(status_table(store, run_id), console=console, refresh_per_second=2) as live:
            while True:
                try:
                    live.update(status_table(store, run_id))
                except (OSError, ValueError):
                    pass  # A writer may be replacing a snapshot or recovering it.
                time.sleep(interval)
    except KeyboardInterrupt:
        pass
