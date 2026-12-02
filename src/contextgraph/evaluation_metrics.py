"""Scoring primitives for labeled benchmark items and observed timings."""

from __future__ import annotations

import math
import statistics
from collections import Counter
from time import perf_counter_ns


def ratio(numerator, denominator, *, interval=True):
    if not 0 <= numerator <= denominator:
        raise ValueError("require 0 <= numerator <= denominator")
    result = {"value": None, "status": "unavailable", "n": denominator, "hits": numerator}
    if not denominator:
        return result
    p = numerator / denominator
    result.update(value=p, status="measured")
    if interval:
        z = 1.959963984540054
        n = denominator
        center = (p + z*z/(2*n)) / (1 + z*z/n)
        radius = z * math.sqrt((p*(1-p) + z*z/(4*n))/n) / (1 + z*z/n)
        result["wilson95"] = [max(0.0, center-radius), min(1.0, center+radius)]
    return result


def unavailable(reason):
    return {"value": None, "status": "unavailable", "reason": reason}


def drift_metrics(rows):
    counts = Counter()
    for row in rows:
        expected = bool(row["expected"]["categories"])
        state = row["prediction"]["assessment"]
        predicted = state == "affected"
        if state == "indeterminate":
            counts["abstained_positive" if expected else "abstained_negative"] += 1
        elif predicted:
            counts["tp" if expected else "fp"] += 1
        else:
            counts["fn" if expected else "tn"] += 1
    tp, fp, fn, tn, ap, an = (counts[key] for key in ("tp", "fp", "fn", "tn", "abstained_positive", "abstained_negative"))
    n = len(rows)
    matches = sum(row["prediction"]["assessment"] != "indeterminate" and
                  set(row["expected"]["categories"]) == set(row["prediction"]["categories"]) for row in rows)
    # Binary alert metrics count abstained positives as missed alerts. Negative
    # abstentions remain separate from true negative decisions.
    f1 = ratio(2*tp, 2*tp + fp + fn + ap, interval=False)
    affected = [row for row in rows if row["expected"]["categories"]]
    findings = [valid for row in affected for valid in row["traceability"]]
    return {"counts": {key: counts[key] for key in
                       ("tp", "fp", "fn", "tn", "abstained_positive", "abstained_negative")},
            "precision": ratio(tp, tp+fp, interval=False), "recall": ratio(tp, tp+fn+ap, interval=False),
            "f1": f1, "false_positive_rate": ratio(fp, fp+tn+an, interval=False),
            "false_negative_rate": ratio(fn+ap, tp+fn+ap, interval=False),
            "decision_coverage": ratio(n-ap-an, n, interval=False),
            "classification_accuracy": ratio(matches, n, interval=False),
            "severity_category_accuracy": ratio(sum(row["expected"]["severity"] == row["prediction"]["severity"]
                                                    for row in affected), len(affected), interval=False),
            "remediation_accuracy": ratio(sum(row["expected"]["action"] == row["prediction"]["action"]
                                              for row in rows), n, interval=False),
            "evidence_traceability": ratio(sum(findings), len(findings), interval=False)}


class Timings:
    def __init__(self):
        self.rows = []

    def call(self, stage, workload, function, *args, **kwargs):
        started = perf_counter_ns()
        try:
            result = function(*args, **kwargs)
        except Exception:
            self.record(stage, workload, started, status="error")
            raise
        self.record(stage, workload, started)
        return result

    def record(self, stage, workload, started, *, status="measured"):
        self.rows.append({"stage": stage, "workload": workload, "status": status,
                          "milliseconds": (perf_counter_ns()-started)/1_000_000})

    def summary(self):
        groups = {}
        for row in self.rows:
            if row["status"] == "measured":
                groups.setdefault((row["workload"], row["stage"]), []).append(row["milliseconds"])
        return [{"workload": workload, "stage": stage, "n": len(values),
                 "median_ms": statistics.median(values),
                 "p95_ms": sorted(values)[min(len(values)-1, math.ceil(len(values)*.95)-1)]}
                for (workload, stage), values in sorted(groups.items())]
