#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ODIRA Demo Hub - Steps 1 and 2
==============================
A small program that sits between the 5-asset demo model (skid) and the ERP.

What it does:
  1. Receiving door : the model sends its message here when a knob moves.
  2. Reset door     : the model checks here to know when to turn lights green.
  3. Key check      : only a sender with the right key is accepted.
  4. Saves messages and ignores repeats.
  5. Test page      : shows the five machines and their current stage.
  6. Calculation    : for each machine it runs the six-stage engine (engine.py)
                      and shows index, days to limit, cost comparison and the rule.

It needs only Python 3. It runs the same way on Windows and Mac.

Start it with:   python3 hub.py      (Windows: double-click start_hub.bat)
Stop it with :   Control + C

All data here is SIMULATED demo data.
"""

import argparse
import json
import os
import secrets
import socket
import sqlite3
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import engine as eng

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# The five machines on the model. These IDs must never change.
ASSETS = ["MTR-01", "BRG-02", "GBX-03", "PMP-04", "FLT-05"]
ASSET_NAMES = {
    "MTR-01": "Drive motor",
    "BRG-02": "Bearing",
    "GBX-03": "Gearbox",
    "PMP-04": "Slurry pump",
    "FLT-05": "Utility air filter",
}

STAGES = ["S0", "S1", "S2", "S3", "S4"]
STAGE_LABELS = {
    "S0": "NORMAL",
    "S1": "SPIKE",
    "S2": "WATCH",
    "S3": "REVIEW",
    "S4": "CRITICAL",
}

EVENT_TYPES = ("STATUS_CHANGE", "HEARTBEAT", "BOOT")

# A knob wobbles a little even when nobody touches it.
# A knob move smaller than this is treated as "not moved".
KNOB_MOVE_LIMIT = 5.0

MAX_BODY_BYTES = 64 * 1024
MAX_SAVED_MESSAGES = 5000


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def lan_address():
    """Find this computer's address on the Wi-Fi network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no data is actually sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# --------------------------------------------------------------------------
# Settings (saved in data/config.json, made automatically on first start)
# --------------------------------------------------------------------------

def load_config(data_dir):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "config.json")
    defaults = {
        "port": 8080,
        "device_key": "",
        "skid_id": "SKID-B52-01",
        "model_timeout_seconds": 15,
    }
    cfg = dict(defaults)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    if not cfg.get("device_key"):
        # A fresh random key, made on this computer only.
        cfg["device_key"] = "odira_" + secrets.token_urlsafe(24)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return cfg


# --------------------------------------------------------------------------
# Reading and checking a message
# --------------------------------------------------------------------------

def norm_stage(value):
    if isinstance(value, bool):
        raise ValueError("stage must be S0 to S4")
    if isinstance(value, int) and 0 <= value <= 4:
        return "S%d" % value
    if isinstance(value, str):
        v = value.strip().upper()
        if v in STAGES:
            return v
        if v in ("0", "1", "2", "3", "4"):
            return "S" + v
    raise ValueError("stage must be S0 to S4, got %r" % (value,))


def norm_knob(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("knob must be a number from 0 to 100")
    if value < 0 or value > 100:
        raise ValueError("knob must be from 0 to 100, got %r" % (value,))
    return round(float(value), 1)


def norm_asset(value):
    if isinstance(value, str) and value.strip().upper() in ASSETS:
        return value.strip().upper()
    raise ValueError("unknown machine %r. Allowed: %s" % (value, ", ".join(ASSETS)))


# Different ways a machine can be named in a message.
def key_to_asset(key):
    if isinstance(key, bool):
        raise ValueError("unknown machine %r" % (key,))
    if isinstance(key, int):
        key = str(key)
    if isinstance(key, str):
        k = key.strip().upper()
        if k in ASSETS:
            return k
        for prefix in ("MACHINE", "M", ""):
            if k.startswith(prefix) and k[len(prefix):] in ("1", "2", "3", "4", "5"):
                return ASSETS[int(k[len(prefix):]) - 1]
    raise ValueError("unknown machine %r. Allowed: %s (or M1 to M5)" % (key, ", ".join(ASSETS)))


ID_KEYS = ("asset_id", "name", "asset", "machine", "id")
STAGE_KEYS = ("stage", "rul", "rul_state", "state", "trigger_state")
KNOB_KEYS = ("knob", "pct", "health_pct", "percent")


def first_present(d, keys):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def to_map(container, what):
    """Turn {"M1": x, ...} or [x1, x2, ...] or [{"name": "MTR-01", ...}, ...]
    into {"MTR-01": x, ...}."""
    out = {}
    if isinstance(container, dict):
        for key, val in container.items():
            asset = key_to_asset(key)
            if asset in out:
                raise ValueError("machine %s appears twice in %s" % (asset, what))
            out[asset] = val
    elif isinstance(container, list):
        if len(container) > len(ASSETS):
            raise ValueError("%s has more than 5 items" % what)
        for i, item in enumerate(container):
            if isinstance(item, dict):
                asset = None
                for k in ID_KEYS:
                    if k in item:
                        try:
                            asset = key_to_asset(item[k])
                            break
                        except ValueError:
                            continue
                if asset is None:
                    raise ValueError("an item in %s has no machine name" % what)
            else:
                asset = ASSETS[i]
            if asset in out:
                raise ValueError("machine %s appears twice in %s" % (asset, what))
            out[asset] = item
    else:
        raise ValueError("%s must be an object or a list" % what)
    return out


def parse_message(payload, default_skid):
    """Turn a message into a simple list of (machine, stage, knob).

    Accepted shapes:
      A) {"assets": {"MTR-01": {"stage": "S3", "knob": 43}, ...}}
      B) {"assets": {"MTR-01": "S3", ...}}
      C) {"assets": [{"asset_id": "MTR-01", "stage": "S3", "knob": 43}, ...]}
      D) {"asset_id": "MTR-01", "trigger_state": "S3"}        (one machine)
      E) {"stages": {"MTR-01": "S3", ...}, "knob_pct": {"MTR-01": 43, ...}}
         (the skid's own format. The older names "rul_states" and
          "health_pct" also work, and so do lists in machine order.)
      F) {"machines": [{"name": "MTR-01", "rul": "S3", "pct": 43}, ...]}
      G) {"machines": {"machine1": 1, ...}}   old format: 1 = S0, 0 = S4
    Machines can be named MTR-01 ... FLT-05, or M1 ... M5.
    """
    if not isinstance(payload, dict):
        raise ValueError("message must be a JSON object")

    skid_id = payload.get("skid_id") or payload.get("deviceId") or payload.get("source") or default_skid
    if not isinstance(skid_id, str):
        raise ValueError("skid_id must be text")

    event_type = payload.get("event_type", "STATUS_CHANGE")
    if not isinstance(event_type, str) or event_type.strip().upper() not in EVENT_TYPES:
        raise ValueError("event_type must be one of %s" % ", ".join(EVENT_TYPES))
    event_type = event_type.strip().upper()

    seq = payload.get("seq", payload.get("sequence"))
    if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int)):
        raise ValueError("seq must be a whole number")

    readings = []
    fmt = "new"

    def from_entries(container, what):
        for asset, val in to_map(container, what).items():
            if isinstance(val, dict):
                stage = norm_stage(first_present(val, STAGE_KEYS))
                knob = norm_knob(first_present(val, KNOB_KEYS))
            else:
                stage, knob = norm_stage(val), None
            readings.append((asset, stage, knob))

    def is_on_off(container):
        vals = container.values() if isinstance(container, dict) else container
        vals = list(vals) if isinstance(container, (dict, list)) else []
        return bool(vals) and all((v is True or v is False or v in (0, 1, "0", "1")) and not isinstance(v, dict) for v in vals)

    stage_field = next((k for k in ("stages", "rul_states") if k in payload), None)
    knob_field = next((k for k in ("knob_pct", "health_pct", "knobs") if payload.get(k) is not None), None)

    if stage_field:
        fmt = "skid"
        stages = to_map(payload[stage_field], stage_field)
        knobs = to_map(payload[knob_field], knob_field) if knob_field else {}
        for asset, val in stages.items():
            readings.append((asset, norm_stage(val), norm_knob(knobs.get(asset))))
    elif "assets" in payload:
        from_entries(payload["assets"], "assets")
    elif "asset_id" in payload:
        asset = norm_asset(payload.get("asset_id"))
        stage = norm_stage(payload.get("stage", payload.get("trigger_state")))
        readings.append((asset, stage, norm_knob(payload.get("knob"))))
    elif "machines" in payload:
        machines = payload["machines"]
        if is_on_off(machines):
            fmt = "old"
            for asset, val in to_map(machines, "machines").items():
                readings.append((asset, "S0" if val in (1, True, "1") else "S4", None))
        else:
            from_entries(machines, "machines")
    elif event_type == "STATUS_CHANGE":
        raise ValueError("message has no machine data (expected 'stages' or 'assets')")

    # keep machines in the fixed order
    readings.sort(key=lambda r: ASSETS.index(r[0]))

    return {
        "skid_id": skid_id,
        "event_type": event_type,
        "seq": seq,
        "readings": readings,
        "format": fmt,
    }


# --------------------------------------------------------------------------
# Storage and the rules
# --------------------------------------------------------------------------

class Store:
    def __init__(self, db_path, config):
        self.config = config
        self.lock = threading.Lock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.last_seen = None        # when the model last talked to us
        self.heartbeats = 0
        self.last_seq = None
        self.last_skid = None
        # Step 2: the calculation engine and its settings
        self.registers = eng.load_registers(os.path.join(BASE_DIR, "registers"))
        self.settings = {
            "planned_shutdown_days": 7,
            "finance_scenario": self.registers["d5"]["default_scenario"],
        }
        self.accelerated = set()    # machines where "trend speeds up" is switched on
        self._setup()

    def _setup(self):
        c = self.db
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS asset_state (
                asset_id    TEXT PRIMARY KEY,
                stage       TEXT NOT NULL,
                knob        REAL,
                updated_at  TEXT,
                source      TEXT,
                reset_count INTEGER NOT NULL DEFAULT 0,
                model_stage TEXT,
                model_knob  REAL,
                override    INTEGER NOT NULL DEFAULT 0,
                ref_stage   TEXT,
                ref_knob    REAL
            );
            CREATE TABLE IF NOT EXISTS changes (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                at        TEXT NOT NULL,
                asset_id  TEXT NOT NULL,
                old_stage TEXT,
                new_stage TEXT NOT NULL,
                knob      REAL,
                source    TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT NOT NULL,
                source      TEXT NOT NULL,
                skid_id     TEXT,
                event_type  TEXT,
                seq         INTEGER,
                result      TEXT NOT NULL,
                note        TEXT,
                body        TEXT
            );
            """
        )
        for asset in ASSETS:
            c.execute(
                "INSERT OR IGNORE INTO asset_state (asset_id, stage, source) VALUES (?, 'S0', 'start')",
                (asset,),
            )
        c.commit()

    # ---- small helpers -------------------------------------------------

    def _log_message(self, source, parsed, result, note, raw):
        body = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        self.db.execute(
            "INSERT INTO messages (received_at, source, skid_id, event_type, seq, result, note, body) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                now_iso(),
                source,
                (parsed or {}).get("skid_id"),
                (parsed or {}).get("event_type"),
                (parsed or {}).get("seq"),
                result,
                note,
                body[:2000],
            ),
        )
        self.db.execute(
            "DELETE FROM messages WHERE id <= (SELECT MAX(id) FROM messages) - ?",
            (MAX_SAVED_MESSAGES,),
        )

    def _set_stage(self, row, stage, knob, source):
        """Write a new stage for one machine. Returns True if the stage changed."""
        at = now_iso()
        changed = row["stage"] != stage
        if changed:
            self.db.execute(
                "INSERT INTO changes (at, asset_id, old_stage, new_stage, knob, source) VALUES (?,?,?,?,?,?)",
                (at, row["asset_id"], row["stage"], stage, knob, source),
            )
        if changed or row["knob"] != knob:
            self.db.execute(
                "UPDATE asset_state SET stage=?, knob=?, updated_at=?, source=? WHERE asset_id=?",
                (stage, knob, at, source, row["asset_id"]),
            )
        return changed

    @staticmethod
    def _knob_close(a, b):
        if a is None or b is None:
            return True
        return abs(a - b) <= KNOB_MOVE_LIMIT

    def mark_model_seen(self):
        with self.lock:
            self.last_seen = time.time()

    # ---- a message arrives ---------------------------------------------

    def ingest(self, payload, source):
        """Handle one message. source is 'model' or 'manual'."""
        with self.lock:
            try:
                parsed = parse_message(payload, self.config["skid_id"])
            except ValueError as err:
                self._log_message(source, None, "rejected", str(err), payload)
                self.db.commit()
                return 400, {"ok": False, "error": str(err)}

            event_type = parsed["event_type"]
            seq = parsed["seq"]

            if source == "model":
                self.last_seen = time.time()
                self.last_skid = parsed["skid_id"]
                if event_type == "HEARTBEAT":
                    self.heartbeats += 1
                if event_type == "BOOT":
                    self.last_seq = None  # the model restarted, its counter starts again
                if seq is not None and event_type == "STATUS_CHANGE":
                    if self.last_seq is not None and seq == self.last_seq:
                        self._log_message(source, parsed, "repeat", "same seq as last message", payload)
                        self.db.commit()
                        return 200, {"ok": True, "result": "repeat", "changed": []}
                    self.last_seq = seq

            changed, held = [], []
            for asset, stage, knob in parsed["readings"]:
                row = self.db.execute(
                    "SELECT * FROM asset_state WHERE asset_id=?", (asset,)
                ).fetchone()

                if source == "manual":
                    # On-screen button. Keep it until the knob on the model is moved.
                    self.db.execute(
                        "UPDATE asset_state SET override=1, ref_stage=model_stage, ref_knob=model_knob "
                        "WHERE asset_id=?",
                        (asset,),
                    )
                    if self._set_stage(row, stage, knob, "manual"):
                        changed.append(asset)
                    continue

                # ---- message from the model ----
                self.db.execute(
                    "UPDATE asset_state SET model_stage=?, model_knob=? WHERE asset_id=?",
                    (stage, knob, asset),
                )
                if row["override"] and row["ref_stage"] is None:
                    # First time the model tells us about this machine after a
                    # manual button. Remember it as the starting point and wait.
                    self.db.execute(
                        "UPDATE asset_state SET ref_stage=?, ref_knob=? WHERE asset_id=?",
                        (stage, knob, asset),
                    )
                    held.append(asset)
                    continue
                if row["override"]:
                    same_as_before = (
                        row["ref_stage"] is not None
                        and stage == row["ref_stage"]
                        and self._knob_close(knob, row["ref_knob"])
                    )
                    if same_as_before:
                        # The knob has not moved since the reset / manual button.
                        held.append(asset)
                        continue
                    self.db.execute(
                        "UPDATE asset_state SET override=0, ref_stage=NULL, ref_knob=NULL WHERE asset_id=?",
                        (asset,),
                    )
                if self._set_stage(row, stage, knob, "model"):
                    changed.append(asset)

            if changed:
                result = "accepted"
            else:
                result = "no_change"
            if event_type != "HEARTBEAT" or changed:
                note = ""
                if changed:
                    note = "changed: " + ", ".join(changed)
                if held:
                    note = (note + " | " if note else "") + "waiting for knob move: " + ", ".join(held)
                if parsed["format"] == "old":
                    note = (note + " | " if note else "") + "old on/off format"
                self._log_message(source, parsed, result, note, payload)
            self.db.commit()

            return 200, {
                "ok": True,
                "result": result,
                "changed": changed,
                "waiting_for_knob_move": held,
                "resets": self._resets(),
                "server_time": now_iso(),
            }

    # ---- reset -----------------------------------------------------------

    def reset(self, asset_id=None):
        """Master reset (all machines) or reset of one machine."""
        with self.lock:
            targets = ASSETS if asset_id is None else [norm_asset(asset_id)]
            for asset in targets:
                row = self.db.execute(
                    "SELECT * FROM asset_state WHERE asset_id=?", (asset,)
                ).fetchone()
                needs_hold = row["model_stage"] not in (None, "S0")
                self.db.execute(
                    "UPDATE asset_state SET reset_count=reset_count+1, override=?, ref_stage=?, ref_knob=? "
                    "WHERE asset_id=?",
                    (
                        1 if needs_hold else 0,
                        row["model_stage"] if needs_hold else None,
                        row["model_knob"] if needs_hold else None,
                        asset,
                    ),
                )
                self._set_stage(row, "S0", None, "reset")
                self.accelerated.discard(asset)
            self._log_message(
                "manual", {"event_type": "RESET"}, "accepted",
                "reset: " + ("all machines" if asset_id is None else targets[0]), {},
            )
            self.db.commit()
            return {"ok": True, "reset": targets, "resets": self._resets()}

    def _resets(self):
        rows = self.db.execute("SELECT asset_id, reset_count FROM asset_state").fetchall()
        counts = {r["asset_id"]: r["reset_count"] for r in rows}
        return {a: counts.get(a, 0) for a in ASSETS}

    # ---- answers for the model and the test page -------------------------

    def skid_state(self):
        with self.lock:
            rows = self.db.execute("SELECT asset_id, stage FROM asset_state").fetchall()
            stages = {r["asset_id"]: r["stage"] for r in rows}
            return {
                "skid_id": self.config["skid_id"],
                "simulated": True,
                "resets": self._resets(),
                "assets": {a: stages.get(a, "S0") for a in ASSETS},
                "server_time": now_iso(),
            }

    def model_connected(self):
        if self.last_seen is None:
            return False, None
        seconds_ago = round(time.time() - self.last_seen, 1)
        return seconds_ago <= self.config["model_timeout_seconds"], seconds_ago

    def update_settings(self, body):
        """Change the planned shutdown day, the cost example, or the speed-up switch."""
        with self.lock:
            if "planned_shutdown_days" in body:
                v = body["planned_shutdown_days"]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > 365:
                    raise ValueError("planned_shutdown_days must be a number from 0 to 365")
                self.settings["planned_shutdown_days"] = v
            if "finance_scenario" in body:
                if body["finance_scenario"] not in self.registers["d5"]["scenarios"]:
                    raise ValueError("unknown cost example. Allowed: %s" % ", ".join(self.registers["d5"]["scenarios"]))
                self.settings["finance_scenario"] = body["finance_scenario"]
            if "accelerate" in body:
                a = body["accelerate"]
                if not isinstance(a, dict):
                    raise ValueError("accelerate must be an object")
                asset = norm_asset(a.get("asset_id"))
                if a.get("on"):
                    self.accelerated.add(asset)
                else:
                    self.accelerated.discard(asset)
            return {"ok": True, "settings": self._settings_view()}

    def _settings_view(self):
        d5 = self.registers["d5"]
        return {
            "planned_shutdown_days": self.settings["planned_shutdown_days"],
            "finance_scenario": self.settings["finance_scenario"],
            "finance_scenarios": {k: v["name"] for k, v in d5["scenarios"].items()},
            "accelerated": sorted(self.accelerated),
        }

    def dashboard(self):
        with self.lock:
            connected, seconds_ago = self.model_connected()
            rows = {
                r["asset_id"]: r
                for r in self.db.execute("SELECT * FROM asset_state").fetchall()
            }
            assets = []
            for a in ASSETS:
                r = rows[a]
                # Rule R-DATA-01: without a trusted reading, show UNKNOWN, never green.
                data_ok, dq_reason = True, ""
                if r["source"] == "start":
                    data_ok, dq_reason = False, "No reading received yet"
                elif r["source"] == "model" and not connected:
                    data_ok, dq_reason = False, "Model is not connected: the last reading is stale"
                scenario = eng.demo_scenario(self.registers, a, r["stage"], accelerated=(a in self.accelerated))
                scenario["data_ok"], scenario["dq_reason"] = data_ok, dq_reason
                result = eng.evaluate(self.registers, a, scenario, {
                    "planned_shutdown_days": self.settings["planned_shutdown_days"],
                    "finance_scenario": self.settings["finance_scenario"],
                })
                assets.append({
                    "asset_id": a,
                    "name": ASSET_NAMES[a],
                    "stage": r["stage"],
                    "label": STAGE_LABELS[r["stage"]],
                    "knob": r["knob"],
                    "updated_at": r["updated_at"],
                    "source": r["source"],
                    "reset_count": r["reset_count"],
                    "waiting_for_knob_move": bool(r["override"]) and r["source"] in ("reset", "manual"),
                    "condition_known": data_ok,
                    "accelerated": a in self.accelerated,
                    "engine": result,
                })
            changes = [
                dict(r) for r in self.db.execute(
                    "SELECT at, asset_id, old_stage, new_stage, knob, source FROM changes ORDER BY id DESC LIMIT 20"
                ).fetchall()
            ]
            messages = [
                dict(r) for r in self.db.execute(
                    "SELECT received_at, source, event_type, seq, result, note FROM messages ORDER BY id DESC LIMIT 15"
                ).fetchall()
            ]
            return {
                "simulated": True,
                "server_time": now_iso(),
                "model": {
                    "connected": connected,
                    "seconds_since_last_message": seconds_ago,
                    "heartbeats": self.heartbeats,
                    "skid_id": self.last_skid,
                },
                "settings": self._settings_view(),
                "assets": assets,
                "changes": changes,
                "messages": messages,
            }


# --------------------------------------------------------------------------
# The test page
# --------------------------------------------------------------------------

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ODIRA Demo Hub - test page</title>
<style>
  :root { --ink:#16202b; --muted:#5b6876; --line:#d9dfe6; --bg:#f3f5f8; --card:#ffffff; }
  * { box-sizing: border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;
         color:var(--ink); background:var(--bg); }
  header { background:#0d2036; color:#fff; padding:14px 22px; display:flex; flex-wrap:wrap;
           gap:12px; align-items:center; justify-content:space-between; }
  header h1 { font-size:18px; margin:0; font-weight:600; }
  .sim { background:#e59a1a; color:#16202b; font-weight:700; font-size:12px; letter-spacing:.06em;
         padding:5px 10px; border-radius:4px; }
  main { max-width:1240px; margin:0 auto; padding:18px 22px 40px; }
  .bar { display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between;
         margin-bottom:12px; }
  .set { display:flex; flex-wrap:wrap; gap:14px; align-items:center; font-size:13px; }
  .set label { display:flex; gap:6px; align-items:center; }
  input[type=number], select { font:inherit; font-size:13px; padding:5px 7px; border:1px solid var(--line);
         border-radius:6px; background:#fff; color:var(--ink); }
  input[type=number] { width:70px; }
  .pill { display:inline-flex; align-items:center; gap:8px; padding:6px 12px; border-radius:999px;
          font-size:13px; font-weight:600; background:#fff; border:1px solid var(--line); }
  .dot { width:10px; height:10px; border-radius:50%; background:#9aa5b1; }
  .pill.on .dot { background:#1a7f37; } .pill.off .dot { background:#c62828; }
  button { font:inherit; font-size:13px; border:1px solid var(--line); background:#fff; color:var(--ink);
           padding:6px 10px; border-radius:6px; cursor:pointer; }
  button:hover { border-color:#8894a1; }
  button.main { background:#0d2036; color:#fff; border-color:#0d2036; font-weight:600; padding:8px 14px; }
  button.on { background:#d9730d; color:#fff; border-color:#d9730d; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px; }
  .card.sel { border-color:#0d2036; box-shadow:0 0 0 2px #0d203622; }
  .card h2 { margin:0; font-size:17px; }
  .card .name { color:var(--muted); font-size:13px; margin-bottom:10px; }
  .chip { display:inline-block; padding:6px 10px; border-radius:6px; font-weight:700; font-size:14px; color:#fff; }
  .S0 { background:#1a7f37; } .S1 { background:#0b6bcb; }
  .S2 { background:#f2c200; color:#16202b; } .S3 { background:#d9730d; } .S4 { background:#c62828; }
  .UNK { background:#6b7683; }
  .facts { font-size:13px; color:var(--muted); margin:10px 0; line-height:1.55; }
  .facts b { color:var(--ink); font-weight:600; }
  .btns { display:flex; flex-wrap:wrap; gap:5px; }
  .btns button { padding:4px 7px; font-size:12px; }
  .small { font-size:12px; color:var(--muted); margin-top:6px; }
  h3 { font-size:15px; margin:26px 0 8px; }
  table { width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line);
          border-radius:10px; overflow:hidden; font-size:13px; }
  th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { background:#eef1f5; font-weight:600; }
  tr:last-child td { border-bottom:none; }
  .wrap { overflow-x:auto; }
  #note { min-height:20px; font-size:13px; color:#c62828; font-weight:600; }
  #detail td:first-child { width:230px; color:var(--muted); }
  #detail tr.head td { background:#0d2036; color:#fff; font-weight:600; }
  .tag { display:inline-block; font-size:11px; font-weight:700; letter-spacing:.04em; padding:2px 6px;
         border-radius:4px; background:#fdecc8; color:#6b4a00; margin-left:6px; }
</style>
</head>
<body>
<header>
  <h1>ODIRA Demo Hub &mdash; test page (Steps 1 and 2)</h1>
  <span class="sim">SIMULATED DATA &middot; TEST PAGE &middot; NOT FOR VISITORS</span>
</header>
<main>
  <div class="bar">
    <span id="conn" class="pill"><span class="dot"></span><span id="connText">Checking...</span></span>
    <div class="set">
      <label>Planned shutdown in <input type="number" id="shutdown" min="0" max="365" step="1"> days</label>
      <label>Cost example <select id="finance"></select></label>
      <button class="main" id="resetAll">Master reset (all machines to S0)</button>
    </div>
  </div>
  <div id="note"></div>
  <div class="grid" id="grid"></div>
  <p class="small">The S0 to S4 buttons are a <b>manual simulation</b>. They follow the same steps as a real
  message from the model. Buttons work only on the computer that runs this program.
  All numbers are <b>Illustrative / Uncalibrated</b>. Decision support only.</p>

  <h3 id="detailTitle">Calculation details</h3>
  <div class="wrap"><table id="detail"><tbody id="detailBody"><tr><td>Click "Details" on a machine to see the six calculation stages.</td></tr></tbody></table></div>

  <h3>Stage changes (latest first)</h3>
  <div class="wrap"><table><thead><tr><th>Time</th><th>Machine</th><th>From</th><th>To</th><th>Knob %</th><th>Came from</th></tr></thead>
  <tbody id="changes"></tbody></table></div>

  <h3>Messages received (latest first)</h3>
  <div class="wrap"><table><thead><tr><th>Time</th><th>From</th><th>Type</th><th>No.</th><th>Result</th><th>Note</th></tr></thead>
  <tbody id="messages"></tbody></table></div>
</main>
<script>
const STAGES = ["S0","S1","S2","S3","S4"];
let selected = "MTR-01";
function el(tag, text, cls){ const e=document.createElement(tag); if(text!==undefined&&text!==null) e.textContent=text; if(cls) e.className=cls; return e; }
function timeOnly(iso){
  if(!iso) return "-";
  const d = new Date(iso);
  if(isNaN(d)) return iso.substring(11,19);
  return d.toLocaleTimeString("en-GB", {timeZone:"Asia/Kolkata", hour12:false});
}
function note(msg){ document.getElementById("note").textContent = msg || ""; }
function num(v, d){ return (v===null||v===undefined) ? "-" : Number(v).toFixed(d===undefined?1:d); }
function money(v, unit){
  if (v===null||v===undefined) return "not estimated";
  if (unit === "\u20B9") return "\u20B9 " + Math.round(v).toLocaleString("en-IN");
  return "\u20B9 " + Number(v).toFixed(2) + " lakh";
}

async function post(path, body){
  try {
    const r = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body||{})});
    const j = await r.json().catch(()=>({}));
    note(r.ok ? "" : (j.error || ("Error " + r.status)));
  } catch(e){ note("Could not reach the hub."); }
  refresh();
}

function row(tb, k, v){ const tr=el("tr"); tr.appendChild(el("td", k)); tr.appendChild(el("td", (v===null||v===undefined||v==="") ? "-" : String(v))); tb.appendChild(tr); }
function head(tb, t){ const tr=el("tr", null, "head"); const td=el("td", t); td.colSpan=2; tr.appendChild(td); tb.appendChild(tr); }

function renderDetail(a){
  const e = a.engine, tb = document.getElementById("detailBody"); tb.replaceChildren();
  document.getElementById("detailTitle").textContent = "Calculation details: " + a.asset_id + " (" + a.name + ")";
  const p = e.parameter;
  head(tb, "What is measured");
  if (p){ row(tb, "Measurement", p.measurement + " (" + p.unit + ")"); row(tb, "Baseline / Limit", p.baseline + " / " + p.limit + " " + p.unit + (p.direction==="decreasing" ? "  (lower is worse)" : ""));
          row(tb, "Source and status", p.source + "  |  " + p.calibration_status); }
  else row(tb, "Register D1", "No parameter row for this machine");

  head(tb, "Stage 1 - Listen to the machine");
  row(tb, "Status", e.stage1.status);
  if (e.stage1.ok){ row(tb, "Reading", e.stage1.reading + " " + e.stage1.unit); row(tb, "Reading comes from", e.stage1.reading_source); }
  else row(tb, "Reason", e.stage1.reason);

  head(tb, "Stage 2 - Understand condition");
  row(tb, "Condition index (shown)", e.stage2.index_display_pct===null||e.stage2.index_display_pct===undefined ? "Hidden / Unknown" : num(e.stage2.index_display_pct) + " %");
  if (e.stage2.index_unbounded_pct!==null && e.stage2.index_unbounded_pct!==undefined){
    row(tb, "Raw index (before 0-100 clip)", num(e.stage2.index_unbounded_pct, 2) + " %");
    row(tb, "Limit breached", e.stage2.breach ? "YES" : "No"); }
  if (e.stage2.note) row(tb, "Note", e.stage2.note);
  row(tb, "Fault type", (e.stage2.fault||"-") + (e.stage2.fault_reason ? "  -  " + e.stage2.fault_reason : ""));
  if (e.stage2.spike) row(tb, "Spike", e.stage2.spike.value + " for " + e.stage2.spike.duration_s + " s  -  " + e.stage2.spike.note);

  head(tb, "Stage 3 - Forecast change");
  if (e.stage3.rate_latest!==null && e.stage3.rate_latest!==undefined) row(tb, "Rate now (per day)", num(e.stage3.rate_latest, 2));
  if (e.stage3.rate_previous!==null && e.stage3.rate_previous!==undefined) row(tb, "Rate before (per day)", num(e.stage3.rate_previous, 2));
  if (e.stage3.acceleration_note) row(tb, "Speeding up?", e.stage3.acceleration_note);
  row(tb, "Time to limit", e.stage3.text);
  if (e.stage3.note) row(tb, "Note", e.stage3.note);

  head(tb, "Stage 4 - Assess intervention risk");
  row(tb, "Waiting blocked?", e.stage4.deferral_blocked ? "YES  -  " + (e.stage4.block_reasons||[]).join("; ") : "No");
  if (e.stage4.planned_shutdown_days!==undefined) row(tb, "Planned shutdown", e.stage4.planned_shutdown_days + " days from now");
  if (e.stage4.p_fail_point_pct!==null && e.stage4.p_fail_point_pct!==undefined)
    row(tb, "Failure chance while waiting", num(e.stage4.p_fail_point_pct) + " %  (range " + num(e.stage4.p_fail_low_pct) + " % to " + num(e.stage4.p_fail_high_pct) + " %)  -  " + e.stage4.p_fail_label);
  if (e.stage4.p_fail_note) row(tb, "How it was found", e.stage4.p_fail_note);

  head(tb, "Stage 5 - Compare consequences");
  const f = e.stage5;
  if (f.c_now!==undefined){
    row(tb, "Cost example", f.name + "  |  " + f.basis);
    row(tb, "Repair now / Planned / Breakdown", money(f.c_now,f.unit) + "  /  " + money(f.c_planned,f.unit) + "  /  " + money(f.c_breakdown,f.unit));
    row(tb, "Break-even failure chance", f.break_even_p_pct===null ? "-" : num(f.break_even_p_pct, 2) + " %");
    if (f.ewc_low!==null && f.ewc_low!==undefined) row(tb, "Expected cost of waiting", money(f.ewc_low,f.unit) + "  to  " + money(f.ewc_high,f.unit));
    row(tb, "Result", f.verdict + "  -  " + f.verdict_text);
  } else row(tb, "Status", (f.status||"-") + (f.reason ? "  -  " + f.reason : ""));

  head(tb, "Stage 6 - Suggest and learn");
  const s6 = e.stage6;
  row(tb, "Rule", s6.lead_rule || "-");
  row(tb, "Suggestion", s6.suggestion);
  row(tb, "Review again", s6.review_trigger);
  row(tb, "Who approves", s6.approver);
  row(tb, "All rules fired", (s6.rules_fired||[]).map(r => r.rule_id + " (" + r.priority + ")").join(", "));
  for (const o of (s6.options||[])) row(tb, o.id + "  " + o.action, o.status + "  -  " + o.note);
  row(tb, "Versions", "Engine " + e.versions.engine + ", D1 " + e.versions.D1 + ", D4 " + e.versions.D4 + ", D5 " + e.versions.D5);
  row(tb, "Important", e.footer);
}

function render(d){
  const conn = document.getElementById("conn"), ct = document.getElementById("connText");
  const m = d.model;
  if (m.seconds_since_last_message === null){ conn.className="pill"; ct.textContent="Model: no message received yet"; }
  else if (m.connected){ conn.className="pill on"; ct.textContent="Model connected (last message " + m.seconds_since_last_message + " s ago)"; }
  else { conn.className="pill off"; ct.textContent="Model NOT connected (last message " + Math.round(m.seconds_since_last_message) + " s ago)"; }

  const sh = document.getElementById("shutdown"), fi = document.getElementById("finance");
  if (document.activeElement !== sh) sh.value = d.settings.planned_shutdown_days;
  if (!fi.options.length){ for (const k in d.settings.finance_scenarios){ const o=el("option", d.settings.finance_scenarios[k]); o.value=k; fi.appendChild(o); } }
  if (document.activeElement !== fi) fi.value = d.settings.finance_scenario;

  const grid = document.getElementById("grid"); grid.replaceChildren();
  for (const a of d.assets){
    const e = a.engine;
    const c = el("div", null, "card" + (a.asset_id===selected ? " sel" : ""));
    c.appendChild(el("h2", a.asset_id));
    c.appendChild(el("div", a.name, "name"));
    if (a.condition_known) c.appendChild(el("span", a.stage + " " + a.label, "chip " + a.stage));
    else c.appendChild(el("span", "UNKNOWN", "chip UNK"));
    const f = el("div", null, "facts");
    const idx = e.stage2.index_display_pct;
    const t = e.stage3.time_to_limit_days;
    const rows = [
      ["Condition", e.summary],
      ["Index", (idx===null||idx===undefined) ? "-" : num(idx) + " %"],
      ["Days to limit", (t===null||t===undefined) ? "-" : num(t)],
      ["Rule", e.stage6.lead_rule || "-"],
      ["Knob", a.knob===null ? "-" : a.knob + " %"],
      ["Updated", timeOnly(a.updated_at)],
      ["Came from", a.source || "-"]];
    for (const [k,v] of rows){ const line=el("div"); line.appendChild(document.createTextNode(k + ": ")); line.appendChild(el("b", v)); f.appendChild(line); }
    if (!a.condition_known) f.appendChild(el("div", e.stage1.reason));
    if (a.waiting_for_knob_move) f.appendChild(el("div", "Waiting for the knob to be moved"));
    c.appendChild(f);
    const b = el("div", null, "btns");
    for (const s of STAGES){ const x=el("button", s); x.onclick=()=>post("/api/v1/demo/simulate",{asset_id:a.asset_id,stage:s}); b.appendChild(x); }
    const r = el("button", "Reset"); r.onclick=()=>post("/api/v1/demo/reset",{asset_id:a.asset_id}); b.appendChild(r);
    if (a.stage === "S3"){ const sp = el("button", a.accelerated ? "Trend speeds up: ON" : "Trend speeds up", a.accelerated ? "on" : "");
      sp.onclick=()=>post("/api/v1/demo/settings",{accelerate:{asset_id:a.asset_id,on:!a.accelerated}}); b.appendChild(sp); }
    const dt = el("button", "Details"); dt.onclick=()=>{ selected=a.asset_id; refresh(); }; b.appendChild(dt);
    c.appendChild(b);
    grid.appendChild(c);
    if (a.asset_id === selected) renderDetail(a);
  }
  const ch = document.getElementById("changes"); ch.replaceChildren();
  for (const x of d.changes){ const tr=el("tr");
    for (const v of [timeOnly(x.at), x.asset_id, x.old_stage||"-", x.new_stage, x.knob===null?"-":x.knob, x.source]) tr.appendChild(el("td", String(v)));
    ch.appendChild(tr); }
  if (!d.changes.length){ const tr=el("tr"); const td=el("td","No changes yet"); td.colSpan=6; tr.appendChild(td); ch.appendChild(tr); }
  const ms = document.getElementById("messages"); ms.replaceChildren();
  for (const x of d.messages){ const tr=el("tr");
    for (const v of [timeOnly(x.received_at), x.source, x.event_type||"-", x.seq===null?"-":x.seq, x.result, x.note||""]) tr.appendChild(el("td", String(v)));
    ms.appendChild(tr); }
  if (!d.messages.length){ const tr=el("tr"); const td=el("td","No messages yet"); td.colSpan=6; tr.appendChild(td); ms.appendChild(tr); }
}

async function refresh(){
  try { const r = await fetch("/api/v1/demo/dashboard"); render(await r.json()); }
  catch(e){ document.getElementById("connText").textContent = "Hub is not running"; document.getElementById("conn").className="pill off"; }
}
document.getElementById("resetAll").onclick = () => post("/api/v1/demo/reset", {});
document.getElementById("shutdown").onchange = (ev) => { const v = Number(ev.target.value); if (ev.target.value !== "" && !isNaN(v)) post("/api/v1/demo/settings", {planned_shutdown_days: v}); };
document.getElementById("finance").onchange = (ev) => post("/api/v1/demo/settings", {finance_scenario: ev.target.value});
refresh(); setInterval(refresh, 1000);
</script>
</body>
</html>
"""


# --------------------------------------------------------------------------
# The web doors
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    store = None      # set in main()
    config = None
    server_version = "ODIRADemoHub/1"

    def log_message(self, fmt, *args):
        pass  # keep the Terminal window quiet

    # ---- helpers ----
    def _send(self, code, obj=None, html=None):
        if html is not None:
            data = html.encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _has_key(self):
        key = self.config["device_key"]
        got = self.headers.get("x-device-key", "")
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            got = got or auth[7:].strip()
        return bool(got) and secrets.compare_digest(got.encode(), key.encode())

    def _is_this_computer(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            return None, "message is too big"
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw.strip():
            return {}, None
        try:
            return json.loads(raw.decode("utf-8")), None
        except (ValueError, UnicodeDecodeError):
            return None, "message is not valid JSON"

    # ---- GET ----
    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/":
            return self._send(200, html=PAGE)
        if path == "/health":
            return self._send(200, {"ok": True, "server_time": now_iso()})
        if path == "/api/v1/demo/dashboard":
            return self._send(200, self.store.dashboard())
        if path == "/api/v1/demo/skid-state":
            if not (self._has_key() or self._is_this_computer()):
                return self._send(401, {"ok": False, "error": "wrong or missing key"})
            if self._has_key():
                self.store.mark_model_seen()
            return self._send(200, self.store.skid_state())
        return self._send(404, {"ok": False, "error": "no such address"})

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        body, err = self._read_json()

        if path == "/api/v1/demo/skid-event":
            if not self._has_key():
                print("  [refused] message with wrong or missing key from %s" % self.client_address[0])
                return self._send(401, {"ok": False, "error": "wrong or missing key"})
            if err:
                return self._send(400, {"ok": False, "error": err})
            code, out = self.store.ingest(body, "model")
            if out.get("changed"):
                print("  [model] changed: %s" % ", ".join(out["changed"]))
            elif code != 200:
                print("  [model] message rejected: %s" % out.get("error"))
            return self._send(code, out)

        if path == "/api/v1/demo/settings":
            if not (self._is_this_computer() or self._has_key()):
                return self._send(403, {"ok": False, "error": "Settings can be changed only on the computer that runs the hub."})
            if err or not isinstance(body, dict):
                return self._send(400, {"ok": False, "error": err or "message must be a JSON object"})
            try:
                return self._send(200, self.store.update_settings(body))
            except ValueError as e:
                return self._send(400, {"ok": False, "error": str(e)})

        if path in ("/api/v1/demo/simulate", "/api/v1/demo/reset"):
            if not (self._is_this_computer() or self._has_key()):
                return self._send(403, {"ok": False, "error": "Buttons work only on the computer that runs the hub."})
            if err:
                return self._send(400, {"ok": False, "error": err})
            if not isinstance(body, dict):
                return self._send(400, {"ok": False, "error": "message must be a JSON object"})
            if path == "/api/v1/demo/reset":
                try:
                    out = self.store.reset(body.get("asset_id"))
                except ValueError as e:
                    return self._send(400, {"ok": False, "error": str(e)})
                print("  [reset] %s" % ", ".join(out["reset"]))
                return self._send(200, out)
            code, out = self.store.ingest(body, "manual")
            if out.get("changed"):
                print("  [manual] changed: %s" % ", ".join(out["changed"]))
            return self._send(code, out)

        return self._send(404, {"ok": False, "error": "no such address"})


def main():
    parser = argparse.ArgumentParser(description="ODIRA Demo Hub (Step 1)")
    parser.add_argument("--port", type=int, help="port number (default 8080)")
    parser.add_argument("--data-dir", default=os.path.join(BASE_DIR, "data"),
                        help="folder for settings and saved messages")
    args = parser.parse_args()

    config = load_config(args.data_dir)
    port = args.port or int(config["port"])
    store = Store(os.path.join(args.data_dir, "hub.db"), config)
    Handler.store = store
    Handler.config = config

    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError as e:
        print("Could not start on port %d (%s)." % (port, e))
        print("Something else is using it. Start again with:  --port 8090")
        sys.exit(1)
    server.daemon_threads = True

    ip = lan_address()
    line = "=" * 66
    print(line)
    print(" ODIRA Demo Hub is running.   (SIMULATED demo data)")
    print(line)
    print(" Test page on this computer : http://localhost:%d" % port)
    print("")
    print(" Give these to Soumya for the model:")
    print("   Send messages to    : http://%s:%d/api/v1/demo/skid-event" % (ip, port))
    print("   Check for reset at  : http://%s:%d/api/v1/demo/skid-state" % (ip, port))
    print("   Key                 : %s" % config["device_key"])
    print("")
    print(" This computer and the model must be on the same Wi-Fi.")
    print(" To stop: press Control + C")
    print(line)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
