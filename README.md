# URY PrintOps

A Frappe app that monitors POS printer health through CUPS and exposes the status to the URY ERPNext/POS front end in real time.

## What it does

- **Polls CUPS printers** over IPP and records their queue state (`idle`, `processing`, `stopped`).
- **Pings the printer host** extracted from each CUPS `device-uri` to measure packet loss and success rate.
- **Publishes realtime events** so the POS Printer Health dashboard updates instantly.
- **Stores transient health snapshots** in Redis, surfaced as a **virtual DocType** (`POS Printer Health`) without touching MariaDB.
- Lets operators configure check frequency, timeout, and history length from a single settings page (`POS Printer Settings`).

## Architecture

```text
┌─────────────────────┐     ┌───────────────┐     ┌────────────────────┐
│  Frappe scheduler   │────▶│  CUPSClient   │────▶│  CUPS server (IPP) │
│  check_printers()   │     │  (pycups)     │     │                    │
└─────────────────────┘     └───────────────┘     └────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────────┐
│  For each printer                                                   │
│  - Build health state (CUPS status + ping)                          │
│  - save_health_state()  → Redis (7-day TTL)                         │
│  - add_health_history() → Bounded Redis list                        │
│  - publish_printer_health() → Frappe realtime event                 │
└─────────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────────┐
│  POS Printer Health dashboard / virtual DocType / API               │
│  ury_printops.api.health_ui.get_all_printer_health()                │
└─────────────────────────────────────────────────────────────────────┘
```

## DocTypes and Pages

| Name                  | Type          | Purpose                                                        |
|-----------------------|---------------|----------------------------------------------------------------|
| POS Printer Settings  | Single        | Enable/disable monitoring, interval, timeout, history length.  |
| POS Printer Health    | Virtual       | Live, Redis-backed view of every printer's latest health.      |
| POS Printer Health Dashboard | Page   | Desk page that listens to realtime events and lists printers.  |

## Modules

- `ury_printops.cups.client` — Thin, pooled wrapper around `pycups`.
- `ury_printops.tasks.printer_health` — Scheduled task that polls printers and publishes health.
- `ury_printops.services.redis_state` — Redis persistence for snapshots, history, and scheduler metadata.
- `ury_printops.services.realtime` — Wrapper around `frappe.publish_realtime` for printer health events.
- `ury_printops.api.health_ui` — Whitelisted API consumed by the dashboard.

## Installation

```bash
# From your Frappe bench directory
bench get-app https://github.com/ury-erp/ury_printops.git
bench --site <site-name> install-app ury_printops
```

### Requirements

- Frappe / ERPNext v15+
- Python ≥ 3.10
- `pycups >= 2.0.4` (installed automatically)
- A reachable CUPS server
- Network access from the bench server to the printers for ping checks

## Configuration

Open **POS Printer Settings** in Desk:

- **Enable Printer Health Monitoring** — turn polling on/off.
- **Health Check Interval (Minutes)** — minimum time between CUPS polls (default 10).
- **Health Check Timeout (Seconds)** — timeout used during checks (default 5).
- **Health History Length** — number of recent status entries to keep per printer (default 100).

The scheduler entry in `hooks.py` runs every minute, but the task respects the configured interval internally.

## API

### `ury_printops.api.health_ui.get_all_printer_health`

Whitelisted method that returns the latest health snapshot for each tracked printer. The dashboard calls this on load and refreshes automatically via realtime events.

Example response item:

```json
{
  "printer_key": "localhost:631/printers/receipt-01",
  "printer_name": "receipt-01",
  "host": "192.168.1.10",
  "status": "online",
  "accepting_jobs": true,
  "printer_state": 3,
  "state_reasons": ["none"],
  "packet_loss": 0,
  "success_rate": 100,
  "health": "Excellent",
  "last_checked_at": "2026-08-14T10:15:00+00:00"
}
```

## Development

```bash
cd apps/ury-printops
pre-commit install
```

Pre-commit runs:

- `ruff`
- `eslint`
- `prettier`
- `pyupgrade`

### Running tests

```bash
bench --site <site-name> run-tests --app ury_printops
```

Tests cover the CUPS client, scheduler logic, Redis state, realtime publishing, virtual DocType behaviour, and the dashboard API.

## License

MIT
