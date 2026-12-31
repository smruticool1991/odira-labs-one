#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Runs Ram's verification test cases (workbook tab D6: TC-01 to TC-06)
against the calculation engine and prints PASS or FAIL for each one.

It also writes two files in this folder:
  D6_test_report.txt   - the full report, to send to Ram
  D6_column_G.csv      - the "Actual Software Output" text for column G of tab D6

Run:  python3 run_d6_tests.py        (Windows: double-click run_d6_tests.bat)
"""

import csv
import os
import sys
from datetime import datetime

import engine as eng

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REG = eng.load_registers(os.path.join(BASE_DIR, "registers"))

cases = []      # (test id, name, [(check text, ok, actual)], actual summary, open points)


def near(a, b, tol=0.05):
    return a is not None and abs(a - b) <= tol


def run(asset, stage, shutdown=7, fin="conveyor", accelerated=False, **changes):
    sc = eng.demo_scenario(REG, asset, stage, accelerated=accelerated)
    sc.update(changes.pop("scenario", {}))
    ctx = {"planned_shutdown_days": shutdown, "finance_scenario": fin}
    ctx.update(changes)
    return eng.evaluate(REG, asset, sc, ctx)


def money(v, unit):
    if v is None:
        return "not estimated"
    if unit == "₹":
        return "Rs %s" % format(int(round(v)), ",")
    return "Rs %.2f lakh" % v


# ------------------------------------------------------------------ TC-01
r0 = run("MTR-01", "S0")
r1 = run("MTR-01", "S1")
log = eng.AlertLog()
new_entries = [log.record("MTR-01", r1["stage6"]["lead_rule"], "S1-spike") for _ in range(3)]
hard = run("MTR-01", "S1", scenario={"spike": {"value": 8.5, "duration_s": 2}})
checks = [
    ("S0: index is about 98%", near(r0["stage2"]["index_display_pct"], 98.3, 0.1), "%.1f%%" % r0["stage2"]["index_display_pct"]),
    ("S0: rule R-NORM-01, continue monitoring", r0["stage6"]["lead_rule"] == "R-NORM-01", r0["stage6"]["lead_rule"]),
    ("S1: 6.2 mm/s spike for 2 s is filtered as a transient", r1["stage2"]["spike"]["filtered_as_transient"] is True, str(r1["stage2"]["spike"]["filtered_as_transient"])),
    ("S1: index stays about 98%, no alarm", near(r1["stage2"]["index_display_pct"], 98.3, 0.1) and r1["summary"] == "TRANSIENT VERIFIED", r1["summary"]),
    ("S1: same spike sent 3 times gives 1 log entry (no duplicate alerts)", new_entries == [True, False, False] and len(log.entries) == 1, "%d entry" % len(log.entries)),
    ("Hard limit is never filtered: a spike of 8.5 mm/s goes to R-SAFE-01", hard["stage6"]["lead_rule"] == "R-SAFE-01", hard["stage6"]["lead_rule"]),
]
cases.append(("TC-01", "S0 Normal & S1 Transient Spike", checks,
              "S0: x=2.1 mm/s, index %.1f%%, %s (continue monitoring). S1: spike 6.2 mm/s for 2 s filtered as transient, "
              "index %.1f%%, 1 log entry for 3 repeats, no alarm. Hard-limit spike (8.5) not filtered -> R-SAFE-01."
              % (r0["stage2"]["index_display_pct"], r0["stage6"]["lead_rule"], r1["stage2"]["index_display_pct"]), []))

# ------------------------------------------------------------------ TC-02
r = run("MTR-01", "S2")
checks = [
    ("Index = 73.3%", near(r["stage2"]["index_display_pct"], 73.3, 0.05), "%.1f%%" % r["stage2"]["index_display_pct"]),
    ("Rate r = 0.08 mm/s/day", near(r["stage3"]["rate_latest"], 0.08, 0.001), "%.3f" % r["stage3"]["rate_latest"]),
    ("Time to limit = 55 days", near(r["stage3"]["time_to_limit_days"], 55.0, 0.05), "%.1f days" % r["stage3"]["time_to_limit_days"]),
    ("Rule R-DRIFT-01: open review case", r["stage6"]["lead_rule"] == "R-DRIFT-01", r["stage6"]["lead_rule"]),
    ("No automatic shutdown instruction", "No automatic shutdown" in r["stage6"]["suggestion"] and r["stage5"].get("status") == "not evaluated", r["summary"]),
]
cases.append(("TC-02", "S2 Persistent Drift", checks,
              "x=3.6 mm/s, index %.1f%%, r=%.2f mm/s/day, T=%.0f days. %s: open review case, no shutdown instruction."
              % (r["stage2"]["index_display_pct"], r["stage3"]["rate_latest"], r["stage3"]["time_to_limit_days"], r["stage6"]["lead_rule"]), []))

# ------------------------------------------------------------------ TC-03
r7 = run("MTR-01", "S3", shutdown=7)
r5 = run("MTR-01", "S3", shutdown=5)
r12 = run("MTR-01", "S3", shutdown=12)
rd = run("MTR-01", "S3", shutdown=7, fin="dri")
f7, f5, f12, fd = r7["stage5"], r5["stage5"], r12["stage5"], rd["stage5"]
checks = [
    ("Index = 50.0%", near(r7["stage2"]["index_display_pct"], 50.0, 0.01), "%.1f%%" % r7["stage2"]["index_display_pct"]),
    ("Rate r = 0.30 mm/s/day", near(r7["stage3"]["rate_latest"], 0.30, 0.001), "%.2f" % r7["stage3"]["rate_latest"]),
    ("Time to limit = 10.0 days", near(r7["stage3"]["time_to_limit_days"], 10.0, 0.01), "%.1f days" % r7["stage3"]["time_to_limit_days"]),
    ("Shutdown in 7 days: failure chance 12% (band 6% to 18%) from the labelled demo table",
     near(r7["stage4"]["p_fail_point_pct"], 12, 0.01) and near(r7["stage4"]["p_fail_low_pct"], 6, 0.01) and near(r7["stage4"]["p_fail_high_pct"], 18, 0.01),
     "%s%% (%s%% to %s%%)" % (r7["stage4"]["p_fail_point_pct"], r7["stage4"]["p_fail_low_pct"], r7["stage4"]["p_fail_high_pct"])),
    ("Conveyor, 7 days: waiting cost Rs 67,600 to Rs 1,22,800 against Rs 2,00,000 now",
     f7.get("ewc_low") == 67600 and f7.get("ewc_high") == 122800 and f7.get("c_now") == 200000,
     "%s to %s vs %s" % (money(f7.get("ewc_low"), "₹"), money(f7.get("ewc_high"), "₹"), money(f7.get("c_now"), "₹"))),
    ("Break-even failure chance = 34.78%", near(f7.get("break_even_p_pct"), 34.78, 0.01), "%s%%" % f7.get("break_even_p_pct")),
    ("Rule R-DEMO-03: review planned maintenance", r7["stage6"]["lead_rule"] == "R-DEMO-03" and "review planned maintenance" in r7["stage6"]["suggestion"].lower(), r7["stage6"]["lead_rule"]),
    ("Shutdown moved to 5 days: cost range recalculates (Rs 58,400 to Rs 95,200)",
     f5.get("ewc_low") == 58400 and f5.get("ewc_high") == 95200, "%s to %s" % (money(f5.get("ewc_low"), "₹"), money(f5.get("ewc_high"), "₹"))),
    ("Shutdown moved to 12 days: result changes (limit expected at 10 days, before the shutdown)",
     r12["stage6"]["lead_rule"] == "R-ACCEL-01" and f12.get("status") == "waiting blocked" and near(f12.get("break_even_p_pct"), 34.78, 0.01),
     "%s, %s" % (r12["stage6"]["lead_rule"], f12.get("verdict"))),
    ("Same case with DRI numbers: Rs 5.24 to 11.72 lakh vs 10.33 lakh = FINANCIALLY AMBIGUOUS",
     near(fd.get("ewc_low"), 5.24, 0.005) and near(fd.get("ewc_high"), 11.72, 0.005) and fd.get("verdict") == "FINANCIALLY AMBIGUOUS", fd.get("verdict")),
]
cases.append(("TC-03", "S3 Developing Fault (Synthetic)", checks,
              "Index %.1f%%, r=%.2f mm/s/day, T=%.1f days. Shutdown 7d: P=12%% (6-18%%), conveyor waiting cost %s-%s vs %s now, "
              "break-even %.2f%%, %s -> review planned maintenance (engineer approval). Shutdown 5d: recalculated to %s-%s. "
              "Shutdown 12d: waiting not advised (limit expected at 10d), %s."
              % (r7["stage2"]["index_display_pct"], r7["stage3"]["rate_latest"], r7["stage3"]["time_to_limit_days"],
                 money(f7.get("ewc_low"), "₹"), money(f7.get("ewc_high"), "₹"), money(f7.get("c_now"), "₹"),
                 f7.get("break_even_p_pct"), r7["stage6"]["lead_rule"], money(f5.get("ewc_low"), "₹"), money(f5.get("ewc_high"), "₹"),
                 r12["stage6"]["lead_rule"]),
              ["At 12 days the demo failure-chance table has no value (it stops at 10 days) and the limit is expected at 10 days. "
               "The engine therefore blocks 'wait' and gives no waiting-cost range. Ram to confirm this is the intended behaviour.",
               "The demo table gives 12% for 7 days, but the D5 conveyor example uses a 15% point. This run uses the table (12%). Ram to confirm."]))

# ------------------------------------------------------------------ TC-04A
r = run("MTR-01", "S3", shutdown=7, accelerated=True)
opt4 = [o for o in r["stage6"]["options"] if o["id"] == "OPT-4"][0]
checks = [
    ("Same reading x = 5.0 mm/s, index 50.0%", near(r["stage1"]["reading"], 5.0, 0.001) and near(r["stage2"]["index_display_pct"], 50.0, 0.01), "x=%.1f" % r["stage1"]["reading"]),
    ("Rate jumps from 0.30 to 0.60 mm/s/day", near(r["stage3"]["rate_previous"], 0.30, 0.001) and near(r["stage3"]["rate_latest"], 0.60, 0.001),
     "%.2f -> %.2f" % (r["stage3"]["rate_previous"], r["stage3"]["rate_latest"])),
    ("Time to limit drops to 5.0 days (less than the 7-day shutdown)", near(r["stage3"]["time_to_limit_days"], 5.0, 0.01), "%.1f days" % r["stage3"]["time_to_limit_days"]),
    ("Speeding-up flag is raised", r["stage3"]["acceleration_flag"] is True, str(r["stage3"]["acceleration_flag"])),
    ("Rule R-ACCEL-01: reassess immediately; earlier waiting advice is cancelled", r["stage6"]["lead_rule"] == "R-ACCEL-01" and r["stage4"]["deferral_blocked"], r["stage6"]["lead_rule"]),
    ("Option 'planned shutdown' is blocked", opt4["status"] == "Blocked", opt4["status"]),
]
cases.append(("TC-04A", "Accelerating Trend (Knee-Point)", checks,
              "x=5.0 mm/s, rate %.2f -> %.2f mm/s/day, T drops 10.0 -> %.1f days (< 7d shutdown). Speeding-up flag raised, "
              "waiting advice cancelled, %s: reassess immediately; planned-shutdown option blocked."
              % (r["stage3"]["rate_previous"], r["stage3"]["rate_latest"], r["stage3"]["time_to_limit_days"], r["stage6"]["lead_rule"]), []))

# ------------------------------------------------------------------ TC-04B
r = run("MTR-01", "S3", scenario={"data_ok": False, "dq_reason": "Vibration sensor timeout: last reading is stale"})
rn = run("MTR-01", "S0", scenario={"series": [[0, float("nan")]]})
checks = [
    ("Stale reading: condition = UNKNOWN", r["summary"] == "UNKNOWN", r["summary"]),
    ("No index is shown (never green)", r["stage2"]["index_display_pct"] is None, str(r["stage2"]["index_display_pct"])),
    ("No projected crossing time", r["stage3"]["time_to_limit_days"] is None, str(r["stage3"]["time_to_limit_days"])),
    ("No financial deferral is shown", r["stage5"].get("status") == "hidden", str(r["stage5"].get("status"))),
    ("Rule R-DATA-01: data-quality warning, request field check", r["stage6"]["lead_rule"] == "R-DATA-01", r["stage6"]["lead_rule"]),
    ("A 'not a number' reading is also UNKNOWN", rn["summary"] == "UNKNOWN" and rn["stage6"]["lead_rule"] == "R-DATA-01", rn["summary"]),
]
cases.append(("TC-04B", "Missing / Stale Input Gate", checks,
              "Stale / missing / NaN reading -> Condition UNKNOWN, index hidden, no crossing time, no financial deferral. "
              "%s: data-quality warning, request field verification." % r["stage6"]["lead_rule"], []))

# ------------------------------------------------------------------ TC-05
r = run("MTR-01", "S4", p_band=(0.01, 0.02), p_point=0.015)
rs = run("MTR-01", "S3", scenario={"series": [[-1, 8.0], [0, 8.4]]})
checks = [
    ("x = 8.4 mm/s: raw index is below zero (%.2f%%) and breach is detected before clipping" % r["stage2"]["index_unbounded_pct"],
     r["stage2"]["index_unbounded_pct"] < 0 and r["stage2"]["breach"] is True and r["stage2"]["index_display_pct"] == 0.0, "raw %.2f%%, shown %.1f%%" % (r["stage2"]["index_unbounded_pct"], r["stage2"]["index_display_pct"])),
    ("Financial deferral is BLOCKED even with a very low assumed failure chance (1% to 2%)", r["stage5"].get("status") == "blocked", str(r["stage5"].get("status"))),
    ("Rule R-SAFE-01: urgent escalation", r["stage6"]["lead_rule"] == "R-SAFE-01", r["stage6"]["lead_rule"]),
    ("Breach is caught from the reading itself, even if the stage was sent as S3", rs["stage6"]["lead_rule"] == "R-SAFE-01", rs["stage6"]["lead_rule"]),
]
cases.append(("TC-05", "S4 Critical Safety Override", checks,
              "x=8.4 mm/s >= limit 8.0: raw index %.2f%% (breach detected before clipping; shown %.1f%%). Financial deferral BLOCKED "
              "even with 1-2%% assumed failure chance. %s: urgent escalation per plant procedure."
              % (r["stage2"]["index_unbounded_pct"], r["stage2"]["index_display_pct"], r["stage6"]["lead_rule"]), []))

# ------------------------------------------------------------------ TC-06
c_low = eng.financial_comparison(REG, "conveyor", 0.075, 0.225, 0.15)
c_mid = eng.financial_comparison(REG, "conveyor", 0.15, 0.45, 0.15)
c_high = eng.financial_comparison(REG, "conveyor", 0.40, 0.60)
d = eng.financial_comparison(REG, "dri", 0.06, 0.18, 0.12)
checks = [
    ("Conveyor costs: now Rs 2,00,000, planned Rs 40,000, breakdown Rs 5,00,000", (c_mid["c_now"], c_mid["c_planned"], c_mid["c_breakdown"]) == (200000, 40000, 500000), "%s / %s / %s" % (c_mid["c_now"], c_mid["c_planned"], c_mid["c_breakdown"])),
    ("Conveyor break-even = 34.78%", near(c_mid["break_even_p_pct"], 34.78, 0.01), "%s%%" % c_mid["break_even_p_pct"]),
    ("Conveyor point at 15% = Rs 1,09,000", c_mid["ewc_point"] == 109000, money(c_mid["ewc_point"], "₹")),
    ("Conveyor 7.5%-22.5%: Rs 74,500 to Rs 1,43,500 = WAITING LOWER", (c_low["ewc_low"], c_low["ewc_high"], c_low["verdict"]) == (74500, 143500, "WAITING LOWER"), c_low["verdict"]),
    ("Conveyor 15%-45%: Rs 1,09,000 to Rs 2,47,000 = FINANCIALLY AMBIGUOUS", (c_mid["ewc_low"], c_mid["ewc_high"], c_mid["verdict"]) == (109000, 247000, "FINANCIALLY AMBIGUOUS"), c_mid["verdict"]),
    ("Conveyor 40%-60%: Rs 2,24,000 to Rs 3,16,000 = IMMEDIATE LOWER", (c_high["ewc_low"], c_high["ewc_high"], c_high["verdict"]) == (224000, 316000, "IMMEDIATE LOWER"), c_high["verdict"]),
    ("DRI break-even = 15.43%", near(d["break_even_p_pct"], 15.43, 0.01), "%s%%" % d["break_even_p_pct"]),
    ("DRI 6%-18%: Rs 5.24 to 11.72 lakh vs 10.33 lakh = FINANCIALLY AMBIGUOUS; point at 12% = 8.48 lakh",
     near(d["ewc_low"], 5.24, 0.005) and near(d["ewc_high"], 11.72, 0.005) and near(d["ewc_point"], 8.48, 0.005) and d["verdict"] == "FINANCIALLY AMBIGUOUS", d["verdict"]),
    ("No 'saving' is claimed when the range crosses the repair-now cost", "No saving is claimed" in d["verdict_text"] and "No saving is claimed" in c_mid["verdict_text"], "ok"),
]
cases.append(("TC-06", "Financial Cross-Check (Conveyor & DRI)", checks,
              "Conveyor: break-even %.2f%%; 15-45%% band %s-%s vs %s -> %s. DRI: break-even %.2f%%; 6-18%% band Rs %.2f-%.2f lakh "
              "vs %.2f lakh -> %s. No saving claimed."
              % (c_mid["break_even_p_pct"], money(c_mid["ewc_low"], "₹"), money(c_mid["ewc_high"], "₹"), money(c_mid["c_now"], "₹"),
                 c_mid["verdict"], d["break_even_p_pct"], d["ewc_low"], d["ewc_high"], d["c_now"], d["verdict"]), []))

# ------------------------------------------------------------------ extra checks (not in D6)
pump = run("PMP-04", "S3")
gbx = run("GBX-03", "S3")
extra = [
    ("Bearing life at 1.25x / 1.5x / 2x load = 51.2% / 29.6% / 12.5%",
     near(eng.relative_life_pct(1.25), 51.2, 0.05) and near(eng.relative_life_pct(1.5), 29.6, 0.05) and near(eng.relative_life_pct(2.0), 12.5, 0.05),
     "%.1f / %.1f / %.1f" % (eng.relative_life_pct(1.25), eng.relative_life_pct(1.5), eng.relative_life_pct(2.0))),
    ("Survival formula 1 - 0.748/0.85 = 12.0%", near(100 * eng.conditional_p_fail(0.85, 0.748), 12.0, 0.01), "%.1f%%" % (100 * eng.conditional_p_fail(0.85, 0.748))),
    ("'Lower is worse' direction works: pump at 8.75 bar (10.5 -> 7.0) = 50.0%", near(pump["stage2"]["index_display_pct"], 50.0, 0.05) and near(pump["stage3"]["time_to_limit_days"], 10.0, 0.05), "%.1f%%" % pump["stage2"]["index_display_pct"]),
    ("Gearbox has no D1 row, so no index is invented for it", gbx["summary"] == "NO D1 ENTRY" and gbx["stage2"]["index_display_pct"] is None, gbx["summary"]),
    ("Fault type shows 'Not Assessed' (no spectrum evidence in the demo)", r7["stage2"]["fault"] == "Not Assessed", r7["stage2"]["fault"]),
]

# ------------------------------------------------------------------ print and save
lines = []
lines.append("ODIRA - D6 VERIFICATION TEST REPORT")
lines.append("Run at: %s" % datetime.now().astimezone().isoformat(timespec="seconds"))
lines.append("Engine: %s | Registers: D1 %s, D4 %s, D5 %s" % (REG["versions"]["engine"], REG["versions"]["D1"], REG["versions"]["D4"], REG["versions"]["D5"]))
lines.append("All Expo numbers are Illustrative / Uncalibrated. Decision support only.")
lines.append("=" * 78)
total = passed = 0
rows = []
for tid, name, checks, actual, open_points in cases:
    ok_all = all(ok for _, ok, _ in checks)
    lines.append("")
    lines.append("%s  %s  ->  %s" % (tid, name, "PASS" if ok_all else "FAIL"))
    for text, ok, got in checks:
        total += 1
        passed += 1 if ok else 0
        lines.append("   [%s] %s   (got: %s)" % ("ok" if ok else "XX", text, got))
    for p in open_points:
        lines.append("   OPEN POINT FOR RAM: " + p)
    rows.append((tid, name, actual, "PASS" if ok_all else "FAIL", " | ".join(open_points)))

lines.append("")
lines.append("EXTRA CHECKS (not part of D6)")
extra_ok = True
for text, ok, got in extra:
    total += 1
    passed += 1 if ok else 0
    extra_ok = extra_ok and ok
    lines.append("   [%s] %s   (got: %s)" % ("ok" if ok else "XX", text, got))

lines.append("")
lines.append("=" * 78)
cases_passed = sum(1 for r in rows if r[3] == "PASS")
lines.append("TEST CASES PASSED: %d of %d     (single checks passed: %d of %d)" % (cases_passed, len(rows), passed, total))
lines.append("Status in the workbook stays 'Pending' until Ram reviews and signs off.")

report = "\n".join(lines)
print(report)
with open(os.path.join(BASE_DIR, "D6_test_report.txt"), "w", encoding="utf-8") as f:
    f.write(report + "\n")
with open(os.path.join(BASE_DIR, "D6_column_G.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Test ID", "Case Name", "Actual Software Output (for column G)", "Software result", "Open points for Ram"])
    w.writerows(rows)

sys.exit(0 if passed == total else 1)
