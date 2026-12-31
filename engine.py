#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ODIRA calculation engine - Step 2
=================================
Follows Ram's six stages (Solution document, section 2, and workbook tab D2):

  Stage 1  Listen to the machine     -> is the reading trusted?
  Stage 2  Understand condition      -> condition index (%), fault diagnosis
  Stage 3  Forecast change           -> rate, speeding-up flag, days to limit
  Stage 4  Assess intervention risk  -> safety blocks, failure chance band
  Stage 5  Compare consequences      -> cost of waiting vs repairing now
  Stage 6  Suggest and learn         -> rule fired, suggestion, options

Every stage returns its own numbers, so an engineer can check each step.

No answers are typed in. All numbers come from the files in the "registers"
folder (copies of workbook tabs D1, D4, D5) and from the readings given.

This is DECISION SUPPORT ONLY. It never controls a machine. The final
decision always stays with authorised engineers and management.

All Expo numbers are "Illustrative / Uncalibrated".
"""

import json
import math
import os

ENGINE_VERSION = "engine-1.0-EXPO"

ASSETS = ["MTR-01", "BRG-02", "GBX-03", "PMP-04", "FLT-05"]

RULE_ORDER = ["R-SAFE-01", "R-DATA-01", "R-NORM-01", "R-DRIFT-01", "R-ACCEL-01",
              "R-DEMO-03", "R-FIN-WAIT", "R-FIN-AMB", "R-FIN-NOW"]

FOOTER = ("Decision support only. Final approval stays with authorised "
          "engineers and management.")


# --------------------------------------------------------------------------
# Loading the register files
# --------------------------------------------------------------------------

def load_registers(folder):
    def read(name):
        with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
            return json.load(f)
    d1 = read("d1_parameters.json")
    d4 = read("d4_rules.json")
    d5 = read("d5_finance.json")
    scn = read("demo_scenarios.json")
    return {
        "d1": d1,
        "d4": d4,
        "d5": d5,
        "scenarios": scn,
        "rules_by_id": {r["rule_id"]: r for r in d4["rules"]},
        "versions": {
            "engine": ENGINE_VERSION,
            "D1": d1.get("version", "?"),
            "D4": "v1.0",
            "D5": "v1.0-EXPO",
        },
    }


def primary_parameter(reg, asset_id):
    for p in reg["d1"]["parameters"]:
        if p["asset_id"] == asset_id and p.get("primary"):
            return p
    return None


# --------------------------------------------------------------------------
# Model 1 - Condition index  (D2: M1-HI)
# --------------------------------------------------------------------------

def health_index(x, baseline, limit, direction):
    """Returns the index BEFORE and AFTER clipping, and the breach flag.
    The breach is checked on the raw value, before clipping to 0-100."""
    if direction == "increasing":
        if limit <= baseline:
            return {"valid": False, "reason": "INVALID: limit must be above baseline"}
        unbounded = 100.0 * (limit - x) / (limit - baseline)
        breach = x >= limit
    elif direction == "decreasing":
        if baseline <= limit:
            return {"valid": False, "reason": "INVALID: baseline must be above limit"}
        unbounded = 100.0 * (x - limit) / (baseline - limit)
        breach = x <= limit
    else:
        return {"valid": False, "reason": "INVALID: direction must be increasing or decreasing"}
    return {
        "valid": True,
        "unbounded_pct": round(unbounded, 2),
        "display_pct": round(max(0.0, min(100.0, unbounded)), 1),
        "breach": breach,
    }


# --------------------------------------------------------------------------
# Model 3 - Degradation rate and time to limit  (D2: M3-DG)
# --------------------------------------------------------------------------

def _toward_limit_rate(p1, p2, direction):
    """Slope between two points (day, value), counted as movement TOWARD the limit."""
    (d1, x1), (d2, x2) = p1, p2
    if d2 == d1:
        return None
    raw = (x2 - x1) / float(d2 - d1)
    return raw if direction == "increasing" else -raw


def degradation(series, limit, direction, window_points=3, jump_pct=20.0):
    """series = [[day, value], ...]. Uses rolling windows of 'window_points'.

    r  = (x_now - x_before) / N          (D2 formula, end points of the window)
    T  = (L - x_now) / r                 (days until the limit is reached)
    """
    pts = sorted([(float(d), float(v)) for d, v in series], key=lambda p: p[0])
    out = {
        "points_used": len(pts),
        "rate_latest": None, "rate_previous": None, "rate_overall": None,
        "acceleration_flag": False, "acceleration_note": "",
        "time_to_limit_days": None, "text": "",
        "note": "Projected time to the configured limit. NOT a failure date and NOT safe operating time.",
    }
    if not pts:
        out["text"] = "No reliable projected crossing time (no readings)"
        return out

    x_now = pts[-1][1]
    distance = (limit - x_now) if direction == "increasing" else (x_now - limit)
    if distance <= 0:
        out["text"] = "Threshold breached"
        out["time_to_limit_days"] = 0.0
        return out

    if len(pts) < 2:
        out["text"] = "No reliable projected crossing time (not enough comparable readings)"
        out["acceleration_note"] = "Not assessed (not enough readings)"
        return out

    k = max(2, int(window_points))
    start = max(0, len(pts) - k)
    latest = pts[start:]
    out["rate_latest"] = _toward_limit_rate(latest[0], latest[-1], direction)
    out["rate_overall"] = _toward_limit_rate(pts[0], pts[-1], direction)

    prev_start = max(0, start - (k - 1))
    previous = pts[prev_start:start + 1]
    if start > 0 and len(previous) >= 2:
        out["rate_previous"] = _toward_limit_rate(previous[0], previous[-1], direction)
        rp, rl = out["rate_previous"], out["rate_latest"]
        if rp is not None and rl is not None and rp > 0 and rl > rp * (1.0 + jump_pct / 100.0):
            out["acceleration_flag"] = True
            out["acceleration_note"] = "Trend is speeding up: rate went from %.2f to %.2f per day" % (rp, rl)
        else:
            out["acceleration_note"] = "No speeding-up between the last two windows"
    else:
        out["acceleration_note"] = "Not assessed (only one window of readings)"

    r = out["rate_latest"]
    if r is None or r <= 0:
        out["text"] = "No reliable projected crossing time (reading is not moving toward the limit)"
    else:
        t = distance / r
        out["time_to_limit_days"] = round(t, 2)
        out["text"] = "About %.1f days to the configured limit at the current rate" % t

    for key in ("rate_latest", "rate_previous", "rate_overall"):
        if out[key] is not None:
            out[key] = round(out[key], 4)
    return out


# --------------------------------------------------------------------------
# Models 4 and 5 - reference calculators (context only)  (D2: M4-L10, M5-PF)
# --------------------------------------------------------------------------

def l10h_hours(rpm, c_kn, p_load_kn, exponent=3.0):
    """ISO 281 basic rating life. Population benchmark only.
    NEVER use it as a safe waiting time for an installed bearing."""
    if rpm <= 0 or p_load_kn <= 0:
        return None
    return (1000000.0 / (60.0 * rpm)) * (c_kn / p_load_kn) ** exponent


def relative_life_pct(load_ratio, exponent=3.0):
    """Life left (%) when the load is multiplied by 'load_ratio'."""
    return 100.0 / (load_ratio ** exponent)


def conditional_p_fail(s_t, s_t_plus_h):
    """Age-only starting formula: P_fail(h | t) = 1 - S(t+h) / S(t)."""
    if s_t <= 0:
        return None
    return 1.0 - s_t_plus_h / s_t


def bearing_frequencies(rpm, n_elements, ball_dia, pitch_dia, contact_angle_deg=0.0):
    """Bearing defect frequencies in Hz (D3 calculator). Used only when a
    vibration spectrum is available. The Expo demo has none."""
    fr = rpm / 60.0
    ratio = (ball_dia / float(pitch_dia)) * math.cos(math.radians(contact_angle_deg))
    return {
        "shaft_hz": fr,
        "BPFO": (n_elements / 2.0) * fr * (1 - ratio),
        "BPFI": (n_elements / 2.0) * fr * (1 + ratio),
        "BSF": (pitch_dia / (2.0 * ball_dia)) * fr * (1 - ratio ** 2),
        "FTF": (fr / 2.0) * (1 - ratio),
    }


def expo_p_fail(reg, horizon_days):
    """Failure chance for a waiting time, from the labelled Expo assumption table.
    Returns (fraction or None, note)."""
    table = reg["d5"]["p_fail_expo_table"]["days_to_percent"]
    pts = sorted((float(k), float(v)) for k, v in table.items())
    h = float(horizon_days)
    if h > pts[-1][0]:
        return None, "Probability not estimated: %g days is beyond the assumption table (max %g days)" % (h, pts[-1][0])
    if h <= pts[0][0]:
        return pts[0][1] / 100.0, "From assumption table (%g-day row)" % pts[0][0]
    for (d1, v1), (d2, v2) in zip(pts, pts[1:]):
        if h == d2:
            return v2 / 100.0, "From assumption table (%g-day row)" % d2
        if d1 < h < d2:
            v = v1 + (v2 - v1) * (h - d1) / (d2 - d1)
            return v / 100.0, "Between table rows %g and %g days (straight-line estimate)" % (d1, d2)
    return None, "Probability not estimated"


# --------------------------------------------------------------------------
# Financial comparison  (D5)
# --------------------------------------------------------------------------

def scenario_costs(reg, scenario_key):
    s = reg["d5"]["scenarios"][scenario_key]
    if "totals" in s:
        t = s["totals"]
        c_now, c_planned, c_breakdown = t["c_now"], t["c_planned"], t["c_breakdown"]
        basis = "Totals as given in workbook tab D5"
    else:
        i = s["inputs"]
        per_hour = i["output_rate_tph"] * i["contribution_per_tonne"]
        c_now = i["repair_now_outage_h"] * per_hour + i["repair_now_direct_cost"]
        c_planned = i["planned_total_cost"]
        c_breakdown = i["breakdown_outage_h"] * per_hour + i["breakdown_direct_cost"]
        basis = "Lost contribution per hour = %g t/h x %g per tonne = %g" % (
            i["output_rate_tph"], i["contribution_per_tonne"], per_hour)
    return {"name": s["name"], "unit": s["currency_unit"], "decimals": s.get("decimals", 0),
            "c_now": c_now, "c_planned": c_planned, "c_breakdown": c_breakdown, "basis": basis}


def financial_comparison(reg, scenario_key, p_low, p_high, p_point=None):
    """Expected waiting cost = (1 - P) x C_planned + P x C_breakdown
       Break-even P          = (C_now - C_planned) / (C_breakdown - C_planned)"""
    c = scenario_costs(reg, scenario_key)
    dec = c["decimals"]

    def ewc(p):
        return round((1.0 - p) * c["c_planned"] + p * c["c_breakdown"], dec)

    out = dict(c)
    out["status"] = "evaluated"
    out["calibration_status"] = reg["d5"]["calibration_status"]
    if c["c_breakdown"] > c["c_planned"]:
        out["break_even_p_pct"] = round(100.0 * (c["c_now"] - c["c_planned"]) / (c["c_breakdown"] - c["c_planned"]), 2)
    else:
        out["break_even_p_pct"] = None

    if p_low is None or p_high is None:
        out.update({"p_low_pct": None, "p_high_pct": None, "ewc_low": None, "ewc_high": None,
                    "ewc_point": None, "verdict": "COSTS ONLY",
                    "verdict_text": "Failure chance not estimated. Scenario costs are shown without a risk conclusion.",
                    "rule": None})
        return out

    out["p_low_pct"] = round(p_low * 100.0, 2)
    out["p_high_pct"] = round(p_high * 100.0, 2)
    out["ewc_low"] = ewc(p_low)
    out["ewc_high"] = ewc(p_high)
    out["p_point_pct"] = None if p_point is None else round(p_point * 100.0, 2)
    out["ewc_point"] = None if p_point is None else ewc(p_point)

    if out["ewc_high"] < c["c_now"]:
        out["verdict"] = "WAITING LOWER"
        out["verdict_text"] = ("Expected waiting cost is lower than repairing now across the whole range. "
                               "Subject to engineering, spares and crew review.")
        out["rule"] = "R-FIN-WAIT"
    elif out["ewc_low"] > c["c_now"]:
        out["verdict"] = "IMMEDIATE LOWER"
        out["verdict_text"] = ("Repairing now costs less than the expected waiting cost across the whole range. "
                               "Verify feasibility, spares and crew.")
        out["rule"] = "R-FIN-NOW"
    else:
        out["verdict"] = "FINANCIALLY AMBIGUOUS"
        out["verdict_text"] = ("The waiting-cost range crosses the cost of repairing now. "
                               "No saving is claimed. Needs engineering judgement.")
        out["rule"] = "R-FIN-AMB"
    return out


# --------------------------------------------------------------------------
# Demo readings for a stage
# --------------------------------------------------------------------------

def demo_scenario(reg, asset_id, stage, accelerated=False):
    """Builds the readings for one machine at one demo stage.
    MTR-01 uses the exact D6 readings. Other machines use the same pattern,
    scaled to their own baseline and limit."""
    sc = reg["scenarios"]
    key = stage
    if stage == "S3" and accelerated and "S3_accelerated" in sc["stages"]:
        key = "S3_accelerated"
    block = sc["stages"][key]
    param = primary_parameter(reg, asset_id)
    ref = sc["reference"]
    scaled = param is not None and asset_id != ref["asset_id"]

    def conv(x):
        if param is None or not scaled:
            return x
        frac = (x - ref["baseline"]) / (ref["limit"] - ref["baseline"])
        return round(param["baseline"] + frac * (param["limit"] - param["baseline"]), 4)

    out = {
        "stage": stage,
        "label": block.get("label", ""),
        "series": [[d, conv(v)] for d, v in block["series"]],
        "spike": None,
        "accelerated": key == "S3_accelerated",
        "data_ok": True,
        "dq_reason": "",
        "reading_source": ("Workbook tab D6 test readings" if not scaled
                           else "Scaled from the D6 motor readings (illustrative)"),
    }
    if block.get("spike"):
        out["spike"] = {"value": conv(block["spike"]["value"]), "duration_s": block["spike"]["duration_s"]}
    return out


# --------------------------------------------------------------------------
# Duplicate alert filter
# --------------------------------------------------------------------------

class AlertLog:
    """Keeps one log entry per (machine, rule) while the condition is unchanged,
    so the same event sent several times does not create nuisance alerts."""

    def __init__(self):
        self.entries = []
        self._last = {}

    def record(self, asset_id, rule_id, signature):
        if self._last.get(asset_id) == (rule_id, signature):
            return False
        self._last[asset_id] = (rule_id, signature)
        self.entries.append({"asset_id": asset_id, "rule_id": rule_id, "signature": signature})
        return True


# --------------------------------------------------------------------------
# The full six-stage evaluation
# --------------------------------------------------------------------------

def _rule(reg, rule_id):
    r = reg["rules_by_id"][rule_id]
    return {"rule_id": r["rule_id"], "priority": r["priority"], "action": r["action"],
            "override": r["override"], "review_trigger": r["review_trigger"],
            "approver": r["approver"], "version": r["version"]}


def _options(reg, stage, breach, accel, wait_blocked, finance):
    out = []
    be = finance.get("break_even_p_pct") if finance else None
    for o in reg["d5"]["options"]:
        item = dict(o)
        status, note = "Feasible", ""
        if o["id"] == "OPT-1":
            note = "Preferred if failure chance is above break-even%s or at S4" % (
                "" if be is None else " (%.1f%%)" % be)
        elif o["id"] == "OPT-2":
            if stage == "S4" or breach:
                status, note = "Blocked", "Not allowed at S4 / limit breached"
            elif accel:
                status, note = "Blocked", "Not allowed while the trend is speeding up"
            else:
                note = "Best action when financially ambiguous"
        elif o["id"] == "OPT-3":
            note = "Strong middle ground if the trend speeds up"
        elif o["id"] == "OPT-4":
            if stage == "S4" or breach:
                status, note = "Blocked", "Blocked at S4 / limit breached"
            elif wait_blocked:
                status, note = "Blocked", "Limit is expected before the planned shutdown"
            else:
                status, note = "Conditional", "Only if waiting is lower and engineering approves"
        elif o["id"] == "OPT-5":
            status, note = "Site-dependent", "Needs a healthy standby unit or buffer"
        item["status"], item["note"] = status, note
        out.append(item)
    return out


def evaluate(reg, asset_id, scenario, context=None):
    """scenario: {"stage", "series", "spike", "data_ok", "dq_reason"}
       context : {"planned_shutdown_days", "finance_scenario", "p_band": (low, high) or None}"""
    context = context or {}
    sc = reg["scenarios"]
    stage = scenario.get("stage")
    shutdown = context.get("planned_shutdown_days")
    fin_key = context.get("finance_scenario") or reg["d5"]["default_scenario"]
    param = primary_parameter(reg, asset_id)

    res = {
        "asset_id": asset_id,
        "declared_stage": stage,
        "simulated": True,
        "calibration_status": reg["scenarios"]["calibration_status"],
        "versions": reg["versions"],
        "footer": FOOTER,
        "parameter": None,
        "stage1": {}, "stage2": {}, "stage3": {}, "stage4": {}, "stage5": {}, "stage6": {},
    }
    fired = []

    def finish(lead_id, summary, extra_text="", replace=False):
        lead = _rule(reg, lead_id) if lead_id else None
        if replace and extra_text:
            text = extra_text
        else:
            text = (lead["action"] if lead else "No rule fired") + ((" " + extra_text) if extra_text else "")
        res["stage6"] = {
            "lead_rule": lead_id,
            "rule_text": lead["action"] if lead else "",
            "suggestion": text,
            "review_trigger": lead["review_trigger"] if lead else "",
            "approver": lead["approver"] if lead else "",
            "rules_fired": [_rule(reg, r) for r in RULE_ORDER if r in fired],
            "options": res["stage6"].get("options", []),
        }
        res["summary"] = summary
        return res

    # ---------------- Stage 1: is the reading trusted? ----------------
    series = scenario.get("series") or []
    problems = []
    if not scenario.get("data_ok", True):
        problems.append(scenario.get("dq_reason") or "Reading missing or stale")
    if not series:
        problems.append("No reading")
    else:
        for d, v in series:
            if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                problems.append("Reading is not a valid number")
                break
    if param is None:
        res["stage1"] = {"ok": False, "status": "No D1 entry",
                         "reason": "This machine has no parameter row in register D1, so its condition cannot be calculated."}
        res["stage2"] = {"index_display_pct": None, "fault": "Not Assessed"}
        res["stage3"] = {"text": "Not calculated"}
        res["stage4"] = {"deferral_blocked": True, "block_reasons": ["No D1 parameter entry"]}
        res["stage5"] = {"status": "not evaluated"}
        return finish(None, "NO D1 ENTRY")

    res["parameter"] = {k: param[k] for k in ("parameter_id", "measurement", "unit", "direction",
                                               "baseline", "limit", "source", "calibration_status")}
    if problems:
        fired.append("R-DATA-01")
        res["stage1"] = {"ok": False, "status": "Data-Quality Warning", "reason": "; ".join(problems)}
        res["stage2"] = {"index_display_pct": None, "index_unbounded_pct": None, "breach": None,
                         "note": "Condition / Risk Unknown. Health score is hidden.",
                         "fault": "Not Assessed"}
        res["stage3"] = {"time_to_limit_days": None, "text": "No projected crossing time (data not trusted)"}
        res["stage4"] = {"deferral_blocked": True, "block_reasons": ["Data quality: " + "; ".join(problems)]}
        res["stage5"] = {"status": "hidden", "reason": "Financial deferral is not shown without trusted data"}
        return finish("R-DATA-01", "UNKNOWN")

    x_now = float(sorted(series, key=lambda p: p[0])[-1][1])
    res["stage1"] = {"ok": True, "status": "Trusted reading", "reading": x_now, "unit": param["unit"],
                     "reading_source": scenario.get("reading_source", "")}

    # ---------------- Stage 2: condition index and fault diagnosis ----------------
    hi = health_index(x_now, param["baseline"], param["limit"], param["direction"])
    if not hi["valid"]:
        fired.append("R-DATA-01")
        res["stage2"] = {"index_display_pct": None, "note": hi["reason"], "fault": "Not Assessed"}
        res["stage4"] = {"deferral_blocked": True, "block_reasons": [hi["reason"]]}
        res["stage5"] = {"status": "hidden"}
        return finish("R-DATA-01", "UNKNOWN")

    spike = scenario.get("spike")
    spike_info = None
    spike_breach = False
    if spike:
        s_hi = health_index(float(spike["value"]), param["baseline"], param["limit"], param["direction"])
        spike_breach = bool(s_hi.get("breach"))
        within = (not spike_breach) and spike["duration_s"] <= sc["transient_max_seconds"]
        spike_info = {
            "value": spike["value"], "duration_s": spike["duration_s"],
            "max_allowed_s": sc["transient_max_seconds"],
            "filtered_as_transient": within,
            "note": ("Short spike within the approved transient criteria. Logged, not alarmed. "
                     "Hard protection trips are never filtered." if within else
                     "Spike is NOT filtered (reaches the limit or lasts too long)."),
        }
    breach = bool(hi["breach"]) or spike_breach or (spike_info is not None and not spike_info["filtered_as_transient"] and spike_breach)

    res["stage2"] = {
        "index_unbounded_pct": hi["unbounded_pct"],
        "index_display_pct": hi["display_pct"],
        "breach": breach,
        "breach_checked_before_clipping": True,
        "note": "Index = distance from baseline toward the limit. It is NOT physical wear.",
        "fault": "Not Assessed",
        "fault_reason": "No spectrum, envelope or inspection evidence is available in the demo.",
        "spike": spike_info,
    }

    # ---------------- Stage 3: rate and time to limit ----------------
    deg = degradation(series, param["limit"], param["direction"],
                      sc["window_points"], sc["acceleration_jump_pct"])
    res["stage3"] = deg
    t_limit = deg["time_to_limit_days"]
    accel = deg["acceleration_flag"]

    # ---------------- Stage 4: safety and constraints first ----------------
    block_reasons = []
    if breach or stage == "S4":
        fired.append("R-SAFE-01")
        block_reasons.append("Safety: limit breached / S4 critical condition")
    limit_before_shutdown = (t_limit is not None and shutdown is not None and not breach and t_limit < float(shutdown))
    if accel:
        block_reasons.append("Trend is speeding up: earlier waiting advice is no longer valid")
    if limit_before_shutdown:
        block_reasons.append("Limit is expected in about %.1f days, before the planned shutdown in %g days" % (t_limit, shutdown))
    wait_blocked = bool(block_reasons)

    finance_stage = stage in sc["finance_applies_to_stages"]
    p_point = p_low = p_high = None
    p_note = "Not applicable at this stage"
    if "p_band" in context and context["p_band"]:
        p_low, p_high = context["p_band"]
        p_point = context.get("p_point")
        p_note = "Band supplied for this check"
    elif finance_stage and shutdown is not None and not wait_blocked:
        p_point, p_note = expo_p_fail(reg, shutdown)
        if p_point is not None:
            rel = reg["d5"]["sensitivity_relative_pct"] / 100.0
            p_low, p_high = p_point * (1 - rel), min(1.0, p_point * (1 + rel))
    elif wait_blocked:
        p_note = "Not used: waiting to the planned shutdown is blocked"

    res["stage4"] = {
        "deferral_blocked": wait_blocked,
        "block_reasons": block_reasons,
        "planned_shutdown_days": shutdown,
        "p_fail_point_pct": None if p_point is None else round(p_point * 100, 2),
        "p_fail_low_pct": None if p_low is None else round(p_low * 100, 2),
        "p_fail_high_pct": None if p_high is None else round(p_high * 100, 2),
        "p_fail_label": reg["d5"]["p_fail_expo_table"]["_label"],
        "p_fail_note": p_note,
    }

    # ---------------- Stage 5: compare consequences ----------------
    finance = None
    if "R-SAFE-01" in fired:
        res["stage5"] = {"status": "blocked",
                         "reason": "Financial deferral is BLOCKED by the safety rule, whatever the cost numbers say."}
    elif finance_stage or context.get("p_band"):
        if wait_blocked:
            c = scenario_costs(reg, fin_key)
            be = None
            if c["c_breakdown"] > c["c_planned"]:
                be = round(100.0 * (c["c_now"] - c["c_planned"]) / (c["c_breakdown"] - c["c_planned"]), 2)
            finance = dict(c, status="waiting blocked", break_even_p_pct=be, verdict="WAITING NOT ADVISED",
                           verdict_text="Waiting to the planned shutdown is not advised: " + "; ".join(block_reasons) + ".",
                           rule=None, ewc_low=None, ewc_high=None, ewc_point=None)
        else:
            finance = financial_comparison(reg, fin_key, p_low, p_high, p_point)
        res["stage5"] = finance
    else:
        res["stage5"] = {"status": "not evaluated", "reason": "Cost comparison applies to a developing fault (S3)."}

    res["stage6"]["options"] = _options(reg, stage, breach, accel, wait_blocked, finance)

    # ---------------- Stage 6: rules in strict priority order ----------------
    if "R-SAFE-01" in fired:
        return finish("R-SAFE-01", "CRITICAL")

    if stage in ("S0", "S1"):
        fired.append("R-NORM-01")
        if spike_info and spike_info["filtered_as_transient"]:
            return finish("R-NORM-01", "TRANSIENT VERIFIED", "(Spike logged under the S1 transient filter.)")
        return finish("R-NORM-01", "NORMAL")

    if stage == "S2":
        fired.append("R-DRIFT-01")
    if accel or limit_before_shutdown:
        fired.append("R-ACCEL-01")

    if finance and finance.get("status") == "evaluated":
        if finance.get("rule"):
            fired.append(finance["rule"])
        fired.append("R-DEMO-03")

    if "R-DRIFT-01" in fired:
        return finish("R-DRIFT-01", "WATCH", "(No automatic shutdown instruction.)")
    if "R-ACCEL-01" in fired:
        return finish("R-ACCEL-01", "REASSESS NOW")
    if "R-DEMO-03" in fired:
        if finance["verdict"] == "WAITING LOWER":
            return finish("R-DEMO-03", "DEVELOPING",
                          "Review planned maintenance at the planned shutdown. Engineer approval required.", replace=True)
        return finish("R-DEMO-03", "DEVELOPING",
                      "%s. Scenario costs are shown without a saving claim. Engineer review required." % finance["verdict"], replace=True)
    return finish(None, "DEVELOPING")
