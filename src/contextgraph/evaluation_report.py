"""Write the system evaluator's machine-readable and publication artifacts."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from reportlab.graphics import renderSVG
from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.graphics.widgets.markers import makeMarker
from reportlab.lib import colors

DISPLAY = ("precision", "recall", "f1", "false_positive_rate", "false_negative_rate", "decision_coverage",
           "classification_accuracy", "severity_category_accuracy", "remediation_accuracy",
           "evidence_traceability", "severity_score_consistency")


def flat_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False)
                             if isinstance(value := row.get(key), (list, dict)) else value for key in fields})


def precision_recall(output, series):
    drawing = Drawing(520, 325)
    drawing.add(String(40, 298, "Probabilistic precision and recall", fontSize=15))
    drawing.add(String(40, 279, "Held-out synthetic replay", fontSize=10))
    data, names = [], []
    for name, points in series.items():
        pairs = [(point["recall"]["value"], point["precision"]["value"]) for point in points
                 if point["recall"]["value"] is not None and point["precision"]["value"] is not None]
        if pairs:
            data.append(pairs)
            names.append(name)
    if data:
        chart = LinePlot()
        chart.x, chart.y, chart.width, chart.height = 72, 84, 405, 175
        chart.xValueAxis.valueMin, chart.xValueAxis.valueMax = 0, 1
        chart.yValueAxis.valueMin, chart.yValueAxis.valueMax = 0, 1
        chart.xValueAxis.valueStep = chart.yValueAxis.valueStep = .2
        chart.data = data
        for index, name in enumerate(names):
            color = (colors.HexColor("#1665ac"), colors.HexColor("#bb481d"))[index % 2]
            chart.lines[index].strokeColor = color
            chart.lines[index].symbol = makeMarker("FilledCircle")
            chart.lines[index].symbol.fillColor = color
            drawing.add(String(73+index*200, 31, name, fillColor=color, fontSize=11))
        drawing.add(chart)
        drawing.add(String(252, 49, "Recall", fontSize=11))
        drawing.add(String(14, 180, "Precision", fontSize=10))
    else:
        drawing.add(String(40, 200, "No judged model predictions available."))
    renderSVG.drawToFile(drawing, str(output))


def latency_chart(output, stages):
    rows = [item for item in stages if item["workload"] in {
        "full_pipeline/complete", "same_commit", "synthetic_workflows", "ofbiz_xml_sample",
        "real_cuad", "enterprise_documents", "semantic_live_llm", "semantic_recorded_fixture", "finpay_git_demo"}]
    height = 85 + 22 * len(rows)
    drawing = Drawing(740, max(145, height))
    drawing.add(String(32, max(145, height)-26, "Median observed latency by stage and workload", fontSize=15))
    if rows:
        chart = HorizontalBarChart()
        chart.x, chart.y, chart.width, chart.height = 310, 43, 370, 22*len(rows)
        labels = [f"{row['stage']} · {row['workload']}" for row in rows]
        data = [math.log10(max(.001, row["median_ms"])) for row in rows]
        chart.data = [data]
        chart.categoryAxis.categoryNames = labels
        chart.categoryAxis.labels.fontSize = 8
        chart.valueAxis.valueMin = min(-1, math.floor(min(data)))
        chart.valueAxis.valueMax = max(1, math.ceil(max(data)))
        chart.valueAxis.valueStep = 1
        chart.bars[0].fillColor = colors.HexColor("#1665ac")
        chart.barSpacing, chart.groupSpacing = 3, 8
        drawing.add(chart)
        drawing.add(String(433, 15, "log10(milliseconds)", fontSize=11))
    renderSVG.drawToFile(drawing, str(output))


def display(value):
    number = value.get("value")
    return f"{number:.3f}" if number is not None else "Unavailable"


def markdown(payload):
    lines = ["# Context drift benchmark", "",
             f"Split **{payload['configuration']['split']}**, seed **{payload['configuration']['seed']}**.",
             "Drift cases are synthetic. Latencies are measured "
             "wall-clock times on the recorded machine. Severity scores are heuristic.", "",
             "## Extraction, linking and validation", "",
             "| Workload | Origin | Metric | Result |",
             "| --- | --- | --- | --- |"]
    for name, workload in payload["extraction"].items():
        if workload.get("status") == "unavailable":
            lines.append(f"| {name} | Unavailable | {workload['reason']} | Unavailable |")
            continue
        for metric, value in workload.items():
            if isinstance(value, dict) and "status" in value:
                reason = f" ({value['reason']})" if value.get("reason") else ""
                lines.append(f"| {name} | {workload['origin']} | {metric} | {display(value)}{reason} |")
        if validation := workload.get("validation"):
            lines.append(f"| {name} | {workload['origin']} | SHACL conformance | "
                         f"{validation['shacl_conforms']} ({validation['shacl_violations']} violations) |")
            lines.append(f"| {name} | {workload['origin']} | Valid assertion fraction | "
                         f"{display(validation['valid_assertion_rate'])} |")
    lines.extend(["", "## Drift, baselines and ablations", "",
                  "| Method | Snapshot condition | Precision | Recall | F1 | FPR | FNR | Coverage | Exact classes | Severity | Remediation | Traceability |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"])
    for item in payload["drift"]["summaries"]:
        values = [display(item["metrics"][name]) for name in DISPLAY[:-1]]
        lines.append("| " + " | ".join([item["method"], item["completeness"], *values]) + " |")
    lines.extend(["", "## Severity, confidence and abstentions", "",
                  "| Method | Snapshot | Repeat consistency | Abstained positives | Abstained negatives |",
                  "| --- | --- | --- | --- | --- |"])
    for item in payload["drift"]["summaries"]:
        if item["method"] != "full_pipeline":
            continue
        metric = item["metrics"]
        lines.append(f"| {item['method']} | {item['completeness']} | {display(metric['severity_score_consistency'])} | "
                     f"{metric['counts']['abstained_positive']} | {metric['counts']['abstained_negative']} |")
    lines.extend(["", "| Same recorded claims | Precision at configured threshold | Recall at configured threshold |",
                  "| --- | --- | --- |"])
    recorded = payload["extraction"]["recorded_fixture"]["corroboration_ablation"]
    for key, metric in recorded.items():
        at_cutoff = metric["at_threshold"]
        lines.append(f"| {key} | {display(at_cutoff['precision'])} | {display(at_cutoff['recall'])} |")
    lines.extend(["", "## Performance", "", "| Workload | Stage | Observations | Median ms | p95 ms |",
                  "| --- | --- | --- | --- | --- |"])
    for stage in payload["performance"]["summary"]:
        lines.append(f"| {stage['workload']} | {stage['stage']} | {stage['n']} | "
                     f"{stage['median_ms']:.3f} | {stage['p95_ms']:.3f} |")
    lines.extend(["", "Each CSV and the detailed JSON accompany this report. The JSON includes per-agent results, "
                  "input fingerprints, confidence intervals and diagnostics.", "",
                  "The [precision–recall figure](precision-recall.svg) uses a fixed replay fixture. "
                  "The [latency figure](latency.svg) shows local and provider stages separately when present.", ""])
    return "\n".join(lines)


def write_report(payload, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "report.md").write_text(markdown(payload), encoding="utf-8")
    predictions = [{**row, **{"expected_" + key: value for key, value in row["expected"].items()},
                    **row["prediction"]} for row in payload["drift"]["predictions"]]
    flat_csv(out / "predictions.csv", predictions,
             ["case", "agent", "method", "group", "completeness", "expected_categories", "expected_severity",
              "expected_action", "assessment", "categories", "severity", "score", "score_status", "action", "traceability"])
    scores = [{"method": entry["method"], "completeness": entry["completeness"], "group": entry["group"],
               "metric": name, **entry["metrics"][name]} for entry in payload["drift"]["summaries"] for name in DISPLAY]
    fields = ["method", "group", "completeness", "metric", "value", "status", "n", "hits", "bootstrap95"]
    flat_csv(out / "metrics.csv", scores, fields)
    abl = [row for row in scores if row["group"] in {"proposed", "ablation"}]
    baseline = {(row["completeness"], row["metric"]): row["value"] for row in abl if row["group"] == "proposed"}
    for row in abl:
        full = baseline[row["completeness"], row["metric"]]
        row["delta_from_full"] = row["value"] - full if row["value"] is not None and full is not None else None
    recorded = payload["extraction"]["recorded_fixture"]["corroboration_ablation"]
    for name, variant in (("with_confidence_boosting", recorded["adjusted_confidence"]),
                          ("without_confidence_boosting", recorded["original_confidence"])):
        for metric in ("precision", "recall"):
            result = variant["at_threshold"][metric]
            full = recorded["adjusted_confidence"]["at_threshold"][metric]["value"]
            value = result["value"]
            abl.append({"method": name, "group": "extraction-ablation", "metric": metric, **result,
                        "delta_from_full": value - full if value is not None and full is not None else None})
    flat_csv(out / "ablation.csv", abl, fields + ["delta_from_full"])
    flat_csv(out / "latency.csv", payload["performance"]["samples"], ["workload", "stage", "status", "milliseconds"])
    flat_csv(out / "latency-summary.csv", payload["performance"]["summary"], ["workload", "stage", "n", "median_ms", "p95_ms"])
    cross = []
    for key, workload in payload["extraction"].items():
        identity = {"workload": key, "origin": workload.get("origin")}
        if workload.get("status") == "unavailable":
            cross.append({**identity, **workload})
        for metric, value in workload.items():
            if isinstance(value, dict) and "status" in value:
                cross.append({**identity, "metric": metric, **value})
        if report := workload.get("validation"):
            cross.extend([
                {**identity, "metric": "shacl_conforms", "status": "measured", "value": report["shacl_conforms"]},
                {**identity, "metric": "valid_assertion_rate", **report["valid_assertion_rate"]},
            ])
    flat_csv(out / "extraction.csv", cross, ["workload", "origin", "metric", "value", "status", "n", "hits", "wilson95", "reason"])
    series, pr = {}, []
    for workload in ("recorded_fixture", "live_llm"):
        for variant, results in payload["extraction"][workload].get("corroboration_ablation", {}).items():
            if workload == "recorded_fixture":
                series["Original confidence" if variant.startswith("original") else "Adjusted confidence"] = results["curve"]
            for point in results["curve"]:
                pr.append({"workload": workload, "variant": variant, "threshold": point["threshold"],
                           "precision": point["precision"]["value"], "recall": point["recall"]["value"],
                           "selected": point["precision"]["n"]})
    flat_csv(out / "precision-recall.csv", pr, ["workload", "variant", "threshold", "precision", "recall", "selected"])
    precision_recall(out / "precision-recall.svg", series)
    latency_chart(out / "latency.svg", payload["performance"]["summary"])
