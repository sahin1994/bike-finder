"""Writes docker/grafana/dashboards/bikes.json. Easier to read and change than the JSON itself.

uv run python scripts/build_grafana_dashboard.py
"""

import json
from pathlib import Path

OUT = Path(__file__).parents[1] / "docker/grafana/dashboards/bikes.json"
GREEN, AMBER, RED = "#00734c", "#f5a800", "#d7263d"


def panel(kind, title, x, y, w, h, query, legend="", unit="short", note="", limits=None, **options):
    steps = [{"color": GREEN, "value": None}]
    steps += [
        {"color": c, "value": v} for c, v in zip((AMBER, RED), limits or (), strict=bool(limits))
    ]
    return {
        "type": kind,
        "title": title,
        "description": note,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "datasource": {"type": "prometheus", "uid": "prometheus"},
        "targets": [
            {"refId": "A", "expr": query, "legendFormat": legend, "instant": kind != "timeseries"}
        ],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "thresholds": {"mode": "absolute", "steps": steps},
                "custom": {"lineWidth": 2, "fillOpacity": 0} if kind == "timeseries" else {},
            },
            "overrides": [],
        },
        "options": options,
    }


# `max by`: just after a release in Kubernetes, the old and the new copy both have numbers
AGE = 'time() - max by (service) (bikes_reading_time_seconds{service="%s"})'
panels = [
    {
        "type": "alertlist",
        "title": "Alarms ringing now",
        "gridPos": {"x": 0, "y": 0, "w": 8, "h": 6},
        "datasource": {"type": "prometheus", "uid": "prometheus"},
        "options": {
            "viewMode": "list",
            "alertInstanceLabelFilter": "",
            "datasource": "Prometheus",
            "stateFilter": {"firing": True, "pending": True},
        },
    },
    panel("stat", "Newest reading", 8, 0, 5, 6, AGE % "collector", unit="s",
          limits=(180, 300), colorMode="background",
          note="The feed is refreshed every minute and is often a minute old itself."),
    panel("stat", "Newest prediction", 13, 0, 5, 6, AGE % "predictor_arrivals",
          unit="s", limits=(240, 420), colorMode="background"),
    panel("stat", "Warnings right today", 18, 0, 6, 6, "max by (model) (bikes_warnings_right)",
          "{{model}}", unit="percentunit", colorMode="none",
          note="The riskiest 1% of moments, 30 minutes ahead. In the test it was about 38%."),
    panel("timeseries", "What it says minus what happens (points)", 0, 6, 12, 8,
          "max by (model, wait) (bikes_promise_gap)", "{{model}}, {{wait}} min",
          note="Zero is honest. Above zero: too many warnings. Counted over the day so far."),
    panel("bargauge", "Clues that look different from the training", 12, 6, 12, 8,
          "topk(8, max by (clue) (abs(bikes_clue_shift)))", "{{clue}}", limits=(0.5, 0.75),
          note="How far the city is from the same hour of the day in training, in usual spreads.",
          orientation="horizontal", displayMode="basic"),
    panel("timeseries", "Stations at risk", 0, 14, 12, 8,
          "max by (model) (bikes_at_risk)", "{{model}}",
          note="They have a bike now, and a 30% risk to have none in half an hour."),
    panel("timeseries", "Time per message (95% are faster)", 12, 14, 12, 8,
          "histogram_quantile(0.95, sum by (service, le) (rate(bikes_work_seconds_bucket[10m])))",
          "{{service}}", unit="s"),
    panel("timeseries", "Problems in 5 minutes", 0, 22, 12, 7,
          "sum by (service, kind) (increase(bikes_problems_total[5m]))", "{{service}}: {{kind}}"),
    panel("timeseries", "Time per answer of the web app (95% are faster)", 12, 22, 12, 7,
          "histogram_quantile(0.95, sum by (path, le) (rate(bikes_api_seconds_bucket[10m])))",
          "{{path}}", unit="s"),
]  # fmt: skip

OUT.write_text(
    json.dumps(
        {
            "uid": "bikes",
            "title": "Bike Finder",
            "timezone": "America/New_York",
            "refresh": "30s",
            "time": {"from": "now-6h", "to": "now"},
            "schemaVersion": 41,
            "panels": [{"id": i, **p} for i, p in enumerate(panels, start=1)],
        },
        indent=1,
    )
    + "\n"
)
print("wrote", OUT)
