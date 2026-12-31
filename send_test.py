#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Test tool: sends made-up messages to the hub, as if it were the model.
Use it to test before the real model arrives.

Examples (run in a second Terminal window while hub.py is running):

  python3 send_test.py MTR-01 S3 --knob 43     one machine goes to S3
  python3 send_test.py --walk                  MTR-01 goes S0, S1, S2, S3, S4 slowly
  python3 send_test.py --heartbeat             "still alive" message
  python3 send_test.py --skid                  Soumya's real sample message (all five machines)
  python3 send_test.py --old                   Soumya's old on/off message format
  python3 send_test.py MTR-01 S3 --wrong-key   should be refused
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS = ["MTR-01", "BRG-02", "GBX-03", "PMP-04", "FLT-05"]


def read_config(data_dir):
    path = os.path.join(data_dir, "config.json")
    if not os.path.exists(path):
        print("Start the hub once first. It makes the key.")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def send(url, key, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            code, body = r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode("utf-8")
    except urllib.error.URLError as e:
        print("Could not reach the hub. Is the hub running?  (%s)" % e.reason)
        sys.exit(1)
    print("Sent    :", json.dumps(payload))
    print("Reply %d:" % code, body)
    print("")
    return code, body


def main():
    p = argparse.ArgumentParser(description="Send made-up model messages to the hub")
    p.add_argument("asset", nargs="?", choices=ASSETS, help="machine, for example MTR-01")
    p.add_argument("stage", nargs="?", help="S0, S1, S2, S3 or S4")
    p.add_argument("--knob", type=float, help="knob position 0 to 100")
    p.add_argument("--walk", action="store_true", help="MTR-01 goes through S0 to S4 slowly")
    p.add_argument("--heartbeat", action="store_true", help="send a 'still alive' message")
    p.add_argument("--skid", action="store_true", help="send Soumya's real sample message")
    p.add_argument("--old", action="store_true", help="send Soumya's old on/off format")
    p.add_argument("--wrong-key", action="store_true", help="send with a wrong key")
    p.add_argument("--url", help="hub address (default http://localhost:<port>)")
    p.add_argument("--data-dir", default=os.path.join(BASE_DIR, "data"))
    a = p.parse_args()

    cfg = read_config(a.data_dir)
    base = a.url or ("http://localhost:%d" % int(cfg["port"]))
    url = base.rstrip("/") + "/api/v1/demo/skid-event"
    key = "this-is-a-wrong-key" if a.wrong_key else cfg["device_key"]
    skid = cfg.get("skid_id", "SKID-B52-01")
    seq = int(time.time() * 1000) % 1000000000

    if a.walk:
        steps = [("S0", 95), ("S1", 78), ("S2", 60), ("S3", 43), ("S4", 12)]
        for i, (stage, knob) in enumerate(steps):
            send(url, key, {"skid_id": skid, "seq": seq + i, "event_type": "STATUS_CHANGE",
                            "assets": {"MTR-01": {"stage": stage, "knob": knob}}})
            time.sleep(2)
        return

    if a.heartbeat:
        send(url, key, {"skid_id": skid, "event_type": "HEARTBEAT"})
        return

    if a.skid:
        send(url, key, {"skid_id": skid, "event_type": "STATUS_CHANGE", "source": "ESP32",
                        "knob_pct": {"MTR-01": 78, "BRG-02": 92, "GBX-03": 60, "PMP-04": 35, "FLT-05": 12},
                        "stages": {"MTR-01": "S1", "BRG-02": "S0", "GBX-03": "S2", "PMP-04": "S3", "FLT-05": "S4"}})
        return

    if a.old:
        send(url, key, {"deviceId": "machine-controller-01", "event_type": "STATUS_CHANGE",
                        "machines": {"machine1": 1, "machine2": 0, "machine3": 1, "machine4": 1, "machine5": 1}})
        return

    if not a.asset or not a.stage:
        p.print_help()
        sys.exit(1)

    entry = {"stage": a.stage.upper()}
    if a.knob is not None:
        entry["knob"] = a.knob
    send(url, key, {"skid_id": skid, "seq": seq, "event_type": "STATUS_CHANGE", "assets": {a.asset: entry}})


if __name__ == "__main__":
    main()
