"""Timeline figure (T009): decision cutoff vs fact availability.

One horizontal lane per record: event_time (diamond), available_at (circle),
ingested_at (square, when present). The decision cutoff is a vertical line.
Records available after the cutoff are red; PROXY records have a dashed
outline; UNKNOWN records are shown in a separate grey lane at the bottom.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import plotly.graph_objects as go

from asoffence.core.models import Bundle, Decision


def _to_ms(dt: datetime) -> float:
    return dt.timestamp() * 1000


def build_timeline_figure(bundle: Bundle, decision: Decision) -> go.Figure:
    cutoff = decision.decision_time
    fig = go.Figure()
    rows: list[dict[str, Any]] = []
    unknown_rows: list[dict[str, Any]] = []
    for fact in bundle.facts:
        entry: dict[str, Any] = {
            "label": f"{fact.record_id} ({fact.field})",
            "available_at": fact.available_at,
            "ingested_at": fact.ingested_at,
            "event_time": fact.event_time,
            "basis": fact.availability_basis.value,
        }
        if fact.availability_basis.value == "UNKNOWN" or fact.available_at is None:
            unknown_rows.append(entry)
        else:
            rows.append(entry)
    rows.sort(key=lambda r: (r["available_at"], r["label"]))

    y = 0
    for entry in rows:
        late = entry["available_at"] >= cutoff
        color = "#d62728" if late else "#1f77b4"
        fig.add_trace(
            go.Scatter(
                x=[_to_ms(entry["available_at"])],
                y=[y],
                mode="markers",
                marker={
                    "size": 12,
                    "color": color,
                    "symbol": "circle",
                    "line": {
                        "width": 2,
                        "dash": "dash" if entry["basis"] == "PROXY" else "solid",
                        "color": "#ff7f0e" if entry["basis"] == "PROXY" else color,
                    },
                },
                name=entry["label"],
                hovertext=(
                    f"{entry['label']}<br>available_at={entry['available_at']}"
                    f"<br>basis={entry['basis']}"
                ),
                showlegend=False,
            )
        )
        if entry["event_time"] is not None:
            fig.add_trace(
                go.Scatter(
                    x=[_to_ms(entry["event_time"])],
                    y=[y],
                    mode="markers",
                    marker={"size": 9, "color": color, "symbol": "diamond"},
                    name=entry["label"] + " event",
                    hovertext=f"{entry['label']}<br>event_time={entry['event_time']}",
                    showlegend=False,
                )
            )
        if entry["ingested_at"] is not None:
            fig.add_trace(
                go.Scatter(
                    x=[_to_ms(entry["ingested_at"])],
                    y=[y],
                    mode="markers",
                    marker={"size": 9, "color": color, "symbol": "square"},
                    name=entry["label"] + " ingested",
                    hovertext=f"{entry['label']}<br>ingested_at={entry['ingested_at']}",
                    showlegend=False,
                )
            )
        y += 1
    for entry in unknown_rows:
        fig.add_trace(
            go.Scatter(
                x=[_to_ms(cutoff)],
                y=[y],
                mode="markers+text",
                marker={"size": 12, "color": "#7f7f7f", "symbol": "x"},
                text=[entry["label"] + " (UNKNOWN)"],
                textposition="middle right",
                name=entry["label"],
                hovertext=f"{entry['label']}<br>availability UNKNOWN",
                showlegend=False,
            )
        )
        y += 1

    fig.add_vline(
        x=_to_ms(cutoff),
        line_width=2,
        line_dash="solid",
        line_color="#000000",
        annotation_text=f"decision {decision.decision_id}",
        annotation_position="top",
    )
    fig.update_layout(
        title="Point-in-time timeline (UTC)",
        xaxis_title="time",
        yaxis={"showticklabels": False, "title": "records"},
        height=max(320, 90 * max(y, 1) + 80),
        margin={"l": 20, "r": 20, "t": 60, "b": 40},
    )
    return fig


__all__ = ["build_timeline_figure"]
