#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-check for the hub. It starts a private copy of the hub on a spare port,
with its own empty data, runs a list of checks and prints PASS or FAIL.

It does not touch your real hub or its saved data.

Run:  python3 run_checks.py
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
results = []


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def call(method, url, body=None, key=None, key_header="bearer"):
    headers = {"Content-Type": "application/json"}
    if key:
        if key_header == "bearer":
            headers["Authorization"] = "Bearer " + key
        else:
            headers["x-device-key"] = key
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8")
        try:
            return e.code, json.loads(text)
        except ValueError:
            return e.code, {}


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name + ((" -> " + detail) if (detail and not ok) else ""))


def main():
    tmp = tempfile.mkdtemp(prefix="odira-hub-check-")
    port = free_port()
    # a short timeout, so the "model went silent" check does not take long
    with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
        json.dump({"model_timeout_seconds": 2}, f)
    proc = subprocess.Popen(
        [sys.executable, os.path.join(BASE_DIR, "hub.py"), "--port", str(port), "--data-dir", tmp],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = "http://127.0.0.1:%d" % port
    event = base + "/api/v1/demo/skid-event"
    state = base + "/api/v1/demo/skid-state"
    dash = base + "/api/v1/demo/dashboard"
    try:
        for _ in range(50):
            try:
                if call("GET", base + "/health")[0] == 200:
                    break
            except Exception:
                time.sleep(0.1)
        with open(os.path.join(tmp, "config.json"), "r", encoding="utf-8") as f:
            key = json.load(f)["device_key"]


        d0 = call("GET", dash)[1]
        check("Before any reading arrives, every machine shows UNKNOWN (never green)",
              all((not a["condition_known"]) and a["engine"]["summary"] in ("UNKNOWN", "NO D1 ENTRY") for a in d0["assets"]), "")
        def stage_of(asset):
            d = call("GET", dash)[1]
            return [a for a in d["assets"] if a["asset_id"] == asset][0]

        def msg(assets, seq=None, event_type="STATUS_CHANGE"):
            body = {"skid_id": "SKID-B52-01", "event_type": event_type, "assets": assets}
            if seq is not None:
                body["seq"] = seq
            return call("POST", event, body, key)

        # --- key check ---
        c, _ = call("POST", event, {"assets": {"MTR-01": "S3"}})
        check("Message without a key is refused", c == 401, str(c))
        c, _ = call("POST", event, {"assets": {"MTR-01": "S3"}}, "wrong-key")
        check("Message with a wrong key is refused", c == 401, str(c))
        check("A refused message changes nothing", stage_of("MTR-01")["stage"] == "S0")

        # --- good message ---
        c, r = msg({"MTR-01": {"stage": "S3", "knob": 43}}, seq=1)
        check("Good message is accepted", c == 200 and r.get("changed") == ["MTR-01"], str(r))
        a = stage_of("MTR-01")
        check("Machine shows the new stage and knob", a["stage"] == "S3" and a["knob"] == 43.0, str(a))
        c, r = call("POST", event, {"skid_id": "SKID-B52-01", "seq": 2, "assets": {"BRG-02": "S2"}}, key, "x-device-key")
        check("Key also works in the 'x-device-key' header", c == 200 and r.get("changed") == ["BRG-02"], str(r))

        # --- repeats ---
        c, r = msg({"MTR-01": {"stage": "S4", "knob": 10}}, seq=3)
        c2, r2 = msg({"MTR-01": {"stage": "S4", "knob": 10}}, seq=3)
        check("Same message sent twice is counted once", r.get("changed") == ["MTR-01"] and r2.get("result") == "repeat", str(r2))
        before = len(call("GET", dash)[1]["changes"])
        for _ in range(5):
            msg({"MTR-01": {"stage": "S4", "knob": 10}, "BRG-02": "S2"}, event_type="HEARTBEAT")
        after = len(call("GET", dash)[1]["changes"])
        check("'Still alive' messages do not create new changes", before == after, "%d -> %d" % (before, after))
        check("Model shows as connected after a message", call("GET", dash)[1]["model"]["connected"] is True)

        # --- bad messages ---
        c, r = msg({"XYZ-99": "S3"}, seq=4)
        check("Unknown machine name is rejected", c == 400, str(r))
        c, r = msg({"MTR-01": "S7"}, seq=5)
        check("Unknown stage is rejected", c == 400, str(r))
        c, r = msg({"MTR-01": {"stage": "S2", "knob": 140}}, seq=6)
        check("Knob above 100 is rejected", c == 400, str(r))
        c, r = call("POST", event, b"this is not json", key)
        check("Broken message is rejected", c == 400, str(r))

        # --- reset ---
        c, s0 = call("GET", state, key=key)
        check("Reset door answers with the right key", c == 200 and set(s0.get("resets", {})) == {"MTR-01", "BRG-02", "GBX-03", "PMP-04", "FLT-05"}, str(s0))
        call("POST", base + "/api/v1/demo/reset", {})
        c, s1 = call("GET", state, key=key)
        all_up = all(s1["resets"][k] == s0["resets"][k] + 1 for k in s0["resets"])
        check("Master reset raises the reset number of all five machines", all_up, str(s1.get("resets")))
        check("Master reset puts all five machines at S0", all(v == "S0" for v in s1["assets"].values()), str(s1.get("assets")))

        msg({"MTR-01": {"stage": "S4", "knob": 11}, "BRG-02": "S2"}, event_type="HEARTBEAT")
        check("After reset, an unmoved knob does not bring the fault back", stage_of("MTR-01")["stage"] == "S0")
        c, r = msg({"MTR-01": {"stage": "S3", "knob": 40}}, seq=7)
        check("After reset, moving the knob works again", stage_of("MTR-01")["stage"] == "S3", str(r))

        msg({"GBX-03": {"stage": "S3", "knob": 45}}, seq=8)
        call("POST", base + "/api/v1/demo/reset", {"asset_id": "GBX-03"})
        c, s2 = call("GET", state, key=key)
        one = s2["resets"]["GBX-03"] == s1["resets"]["GBX-03"] + 1 and s2["resets"]["PMP-04"] == s1["resets"]["PMP-04"]
        check("Reset of one machine changes only that machine", one and s2["assets"]["MTR-01"] == "S3", str(s2))

        # --- manual button and old format ---
        call("POST", base + "/api/v1/demo/simulate", {"asset_id": "PMP-04", "stage": "S3"})
        check("On-screen button changes the stage", stage_of("PMP-04")["stage"] == "S3")
        msg({"PMP-04": "S0"}, event_type="HEARTBEAT")
        msg({"PMP-04": "S0"}, event_type="HEARTBEAT")
        check("On-screen stage stays until the real knob is moved", stage_of("PMP-04")["stage"] == "S3")
        msg({"PMP-04": {"stage": "S2", "knob": 55}}, seq=9)
        check("Real knob move takes over from the on-screen button", stage_of("PMP-04")["stage"] == "S2")

        call("POST", base + "/api/v1/demo/reset", {})
        c, r = call("POST", event, {"deviceId": "machine-controller-01", "event_type": "STATUS_CHANGE",
                                     "machines": {"machine1": 1, "machine2": 0, "machine3": 1, "machine4": 1, "machine5": 1}}, key)
        check("Soumya's old on/off format is understood (0 = S4)", c == 200 and stage_of("BRG-02")["stage"] == "S4", str(r))
        c, r = call("POST", event, {"event_id": "B52-00042", "asset_id": "FLT-05", "trigger_state": "S3",
                                     "source": "SKID_B52", "simulated": True, "sequence": 42}, key)
        check("The brief's one-machine format is understood", c == 200 and stage_of("FLT-05")["stage"] == "S3", str(r))


        # --- the skid's own field names (from Soumya's guide) ---
        call("POST", base + "/api/v1/demo/reset", {})
        c, r = call("POST", event, {"skid_id": "SKID-B52-01", "event_type": "STATUS_CHANGE",
                                     "rul_states": {"M1": "S2", "M2": "S0", "M3": "S0", "M4": "S0", "M5": "S4"},
                                     "health_pct": {"M1": 61, "M2": 95, "M3": 90, "M4": 99, "M5": 12}}, key)
        a = stage_of("MTR-01"); b = stage_of("FLT-05")
        check("Skid fields 'rul_states' and 'health_pct' with M1 to M5 are understood",
              c == 200 and a["stage"] == "S2" and a["knob"] == 61.0 and b["stage"] == "S4", str(r))
        c, r = call("POST", event, {"skid_id": "SKID-B52-01", "event_type": "STATUS_CHANGE",
                                     "machines": ["MTR-01", "BRG-02", "GBX-03", "PMP-04", "FLT-05"],
                                     "rul_states": ["S0", "S3", "S0", "S0", "S0"], "health_pct": [97, 40, 90, 99, 96]}, key)
        a = stage_of("BRG-02")
        check("The same fields as plain lists (in machine order) are understood",
              c == 200 and a["stage"] == "S3" and a["knob"] == 40.0 and stage_of("FLT-05")["stage"] == "S0", str(r))
        c, r = call("POST", event, {"skid_id": "SKID-B52-01", "event_type": "HEARTBEAT",
                                     "machines": [{"id": "M3", "name": "GBX-03", "pct": 30, "rul": "S3", "health": "HEALTHY", "mode": "POT"}]}, key)
        check("A list of machine records (name, rul, pct) is understood", c == 200 and stage_of("GBX-03")["stage"] == "S3", str(r))


        # --- Soumya's real sample message (29 Dec) ---
        call("POST", base + "/api/v1/demo/reset", {})
        sample = {"skid_id": "SKID-B52-01", "event_type": "STATUS_CHANGE", "source": "ESP32",
                  "knob_pct": {"MTR-01": 78, "BRG-02": 92, "GBX-03": 60, "PMP-04": 35, "FLT-05": 12},
                  "stages": {"MTR-01": "S1", "BRG-02": "S0", "GBX-03": "S2", "PMP-04": "S3", "FLT-05": "S4"}}
        c, r = call("POST", event, sample, key)
        got = {x: (stage_of(x)["stage"], stage_of(x)["knob"]) for x in sample["stages"]}
        want = {x: (sample["stages"][x], float(sample["knob_pct"][x])) for x in sample["stages"]}
        check("Soumya's real sample message is read correctly (all five machines)", c == 200 and got == want, str(got))


        # --- Step 2: calculation engine joined to the hub ---
        call("POST", base + "/api/v1/demo/reset", {})
        call("POST", base + "/api/v1/demo/settings", {"planned_shutdown_days": 7, "finance_scenario": "conveyor"})
        call("POST", base + "/api/v1/demo/simulate", {"asset_id": "MTR-01", "stage": "S3"})
        e = stage_of("MTR-01")["engine"]
        check("Engine on the hub: MTR-01 at S3 gives index 50.0% and 10.0 days to limit",
              e["stage2"]["index_display_pct"] == 50.0 and e["stage3"]["time_to_limit_days"] == 10.0, str(e["stage3"]))
        check("Engine on the hub: cost of waiting is Rs 67,600 to Rs 1,22,800, rule R-DEMO-03",
              e["stage5"].get("ewc_low") == 67600 and e["stage5"].get("ewc_high") == 122800 and e["stage6"]["lead_rule"] == "R-DEMO-03", str(e["stage5"]))
        call("POST", base + "/api/v1/demo/settings", {"planned_shutdown_days": 5})
        e = stage_of("MTR-01")["engine"]
        check("Changing the shutdown day recalculates the cost by itself", e["stage5"].get("ewc_low") == 58400 and e["stage5"].get("ewc_high") == 95200, str(e["stage5"]))
        call("POST", base + "/api/v1/demo/settings", {"planned_shutdown_days": 7, "finance_scenario": "dri"})
        e = stage_of("MTR-01")["engine"]
        check("Switching to the DRI cost example gives FINANCIALLY AMBIGUOUS", e["stage5"].get("verdict") == "FINANCIALLY AMBIGUOUS", str(e["stage5"].get("verdict")))
        call("POST", base + "/api/v1/demo/settings", {"finance_scenario": "conveyor", "accelerate": {"asset_id": "MTR-01", "on": True}})
        e = stage_of("MTR-01")["engine"]
        check("'Trend speeds up' drops the time to 5.0 days and fires R-ACCEL-01",
              e["stage3"]["time_to_limit_days"] == 5.0 and e["stage6"]["lead_rule"] == "R-ACCEL-01", str(e["stage6"]["lead_rule"]))
        call("POST", base + "/api/v1/demo/simulate", {"asset_id": "MTR-01", "stage": "S4"})
        e = stage_of("MTR-01")["engine"]
        check("S4 blocks the cost comparison (safety first)", e["stage5"].get("status") == "blocked" and e["stage6"]["lead_rule"] == "R-SAFE-01", str(e["stage5"]))
        c, r = call("POST", base + "/api/v1/demo/settings", {"planned_shutdown_days": -3})
        check("A wrong setting is refused", c == 400, str(r))


        # --- model goes silent: reading becomes stale ---
        msg({"BRG-02": {"stage": "S2", "knob": 60}}, seq=901)
        known_before = stage_of("BRG-02")["condition_known"]
        time.sleep(3)
        a = stage_of("BRG-02")
        check("If the model goes silent, its machine turns UNKNOWN (rule R-DATA-01)",
              known_before is True and a["condition_known"] is False and a["engine"]["stage6"]["lead_rule"] == "R-DATA-01", str(a["engine"]["summary"]))
        msg({"BRG-02": {"stage": "S2", "knob": 60}}, event_type="HEARTBEAT")
        check("When the model talks again, the machine is shown again", stage_of("BRG-02")["condition_known"] is True)

        with urllib.request.urlopen(base + "/", timeout=5) as page:
            html = page.read().decode("utf-8")
        check("Test page opens and says SIMULATED DATA", "SIMULATED DATA" in html and "Master reset" in html)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    passed = sum(1 for r in results if r)
    print("")
    print("%d of %d checks passed." % (passed, len(results)))
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
