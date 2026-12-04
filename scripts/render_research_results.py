"""Render paper-ready results from a final research result bundle."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median


def percent(value):
    if isinstance(value, dict):
        value = value.get("value")
    return f"{value:.1%}" if value is not None else "Unavailable"


def metric(row, key):
    return percent(row.get(key))


def milliseconds(value):
    return f"{value:,.2f}" if value is not None else "unavailable"


def timing(data, stage, workload=None):
    return next((row for row in data["timing_summary"] if row["stage"] == stage and
                 (workload is None or row["workload"] == workload)), {})


def checks(when):
    return "Met" if when else "Unmet"


def render(data):
    e = data["experiments"]
    rows = ["# Results and Discussion", "",
            "We evaluated the system on three Apache OFBiz 24.09.07 modules, an expert-annotated CUAD task,",
            "and held-out synthetic graph and drift scenarios. The provider replay is reported as mocked.",
            "Results refer to the evaluated scope and experimental configuration. Separate scenario-level",
            "records retain all mismatches, abstentions, extraction failures, and unavailable experiments.", ""]
    rows += ["## Deterministic extraction", ""]
    ofbiz = e.get("ofbiz", {})
    if ofbiz.get("by_module"):
        rows += ["| Module | Declaration type | Gold | Predicted | Precision | Recall | F1 |",
                 "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
        for module, categories in ofbiz["by_module"].items():
            for kind, score in categories.items():
                rows.append(f"| {module} | {kind} | {score['gold']} | {score['predicted']} | "
                            f"{metric(score,'precision')} | {metric(score,'recall')} | {metric(score,'f1')} |")
        summary = ofbiz["aggregate"]
        cold = ofbiz["cold"]
        peak = cold.get("peak_bytes")
        memory = f"{peak / 1024**2:,.1f} MiB" if peak else "unavailable"
        rows += ["", f"The independent reference counted **{summary['gold']:,}** declarations. "
                 f"Aggregate coverage was **{metric(summary, 'coverage')}** with "
                 f"{metric(summary, 'precision')} precision. Fresh OFBiz extraction selected "
                 f"{cold['sources_selected']} source files, reported {len(cold['errors'])} parse failures and "
                 f"{len(cold['skipped'])} skipped files, and wrote **{ofbiz['triples']:,} structural triples**. "
                 f"Cold wall time was **{cold['wall_seconds']:.2f} s** and peak process RSS was **{memory}**.",
                 "", f"The extractor exposed {ofbiz['groovy_method_declarations_observed']} Groovy method declarations "
                 "outside the independently scored Java method scope. Missing Groovy gold and unresolved "
                 "reference diagnostics limit the coverage claim. The independent reference is parser-diverse and "
                 "still requires manual confirmation to meet the proposal's definition.", ""]
    else:
        rows += [ofbiz.get("reason", "The full real-source inventory run was unavailable."), ""]
    rows += ["## Probabilistic extraction and ablation", ""]
    semantics = e.get("semantics", {})
    live = semantics.get("cuad_expert_span_selection", {})
    methods = live.get("methods", {})
    if methods:
        prob = methods["probabilistic"]
        rows += [f"With **{prob.get('successful_batches', 0)} successful provider batches**, "
                 f"the sampled CUAD evaluation recorded **{live.get('completed_cases', 0)}/{live.get('n', 0)} "
                 f"requested cases processed**. The observed provider was {', '.join(prob.get('models', [])) or 'unavailable'}.",
                 "", "| Method | Correct out of all sampled cases | Emitted predictions | Agreement | Unsupported | Brier |",
                 "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for name, row in methods.items():
            brier = row.get("brier_score")
            rows.append(f"| {name.replace('_',' ')} | {metric(row,'semantic_accuracy')} | {row.get('claims', 0)} | "
                        f"{metric(row,'corroboration_rate')} | {metric(row,'unsupported_claim_rate')} | "
                        f"{f'{brier:.4f}' if brier is not None else 'Unavailable'} |")
        if prob.get("seconds") is not None:
            rows += ["", f"The seeded live selection pass took {prob['seconds']:.2f} s, including local "
                     f"validation and scoring. The deterministic baseline took {methods['deterministic']['seconds']:.4f} s. "
                     "The two hybrid policies reuse the live requests, so they do not constitute separate provider runs."]
        for bucket in prob.get("confidence_bins", []):
            rows += ["", f"The confidence bin beginning at {bucket['lower_bound']:.1f} contained "
                     f"{bucket['claims']} claims, with mean confidence {percent(bucket['mean_confidence'])} "
                     f"and observed accuracy {percent(bucket['empirical_accuracy'])}."]
        rows += ["", "The CUAD result measures selection from gold-centered public excerpts. Confidence reliability"
                 " applies to model outputs with an observed decision. It does not establish enterprise semantic accuracy.", ""]
    else:
        rows += [live.get("reason", "No live CUAD output was available."), ""]
    reviewed = semantics.get("reviewed_open_ended", {})
    if reviewed.get("semantic_accuracy"):
        rows += [f"Independent open-ended semantic review measured {metric(reviewed, 'semantic_accuracy')} accuracy "
                 f"and {metric(reviewed, 'corroboration')} corroboration.", ""]
    else:
        rows += ["The Section 11 open-ended business-purpose accuracy and corroboration targets remain "
                 "unverified. No qualifying review of 50 sampled business claims was available.", ""]
    mocked = e.get("ablation", {}).get("controlled_replay", {}).get("results", {})
    if mocked:
        rows += ["| Synthetic replay method | Judged correctness | Gold coverage | Unsupported | Local ms |",
                 "| --- | ---: | ---: | ---: | ---: |"]
        for name, row in mocked.items():
            rows.append(f"| {name} | {metric(row,'correctness')} | {metric(row,'coverage')} | "
                        f"{row['unsupported']} | {row['local_ms']:.2f} |")
        rows += ["", "Ablation replays share the measured full scoring cost. Provider and causal performance "
                 "are not inferred from the four-claim fixture.", ""]
    rows += ["## Cross-artifact graph", ""]
    graph = e.get("graph", {})
    for policy, row in graph.get("metrics", {}).items():
        score, edges = row["query_accuracy"], row["fixture_edge_recall"]
        rows.append(f"- **{policy}** answered {score['hits']}/{score['n']} predefined questions "
                    f"and materialized {edges['hits']}/{edges['n']} reviewed synthetic positives. "
                    f"SHACL conformance was {row['validation']['shacl_conforms']}. "
                    f"Assertion coverage was {metric(row['validation'], 'valid_assertion_rate')}. "
                    f"All tested partitions round-tripped and the default graph stayed empty "
                    f"({all(row['named_graph_isolation'].values())}).")
    for name, row in graph.get("sources", {}).items():
        if name == "workflows":
            for source, info in row.items():
                if isinstance(info, dict):
                    rows.append(f"- **{source}** deterministic fixture recall "
                                f"{metric(info,'deterministic_extraction_recall')}, "
                                f"SHACL {info.get('validation', {}).get('shacl_conforms', 'unavailable')}.")
            continue
        validation = row.get("validation", {})
        count = next((row[key] for key in ("contracts", "filings", "documents", "sample_size")
                      if isinstance(row.get(key), int)), None)
        if count is None and isinstance(row.get("documents"), list):
            count = len(row["documents"])
        origin = row.get("origin", row.get("status", "unavailable"))
        rows.append(f"- **{name}** {origin}. " + (f"Count {count}. " if count is not None else "")
                    + (f"SHACL {validation.get('shacl_conforms')}"
                       f"{' on ' + str(validation['shacl_documents']) + ' sampled contract(s)' if 'shacl_documents' in validation else ''}, "
                       f"assertion coverage {metric(validation, 'valid_assertion_rate')}." if validation else
                       row.get("reason", "See the source-level result records.")))
        if row.get("annotation_projection_recall"):
            recall = row["annotation_projection_recall"]
            rows.append(f"  Projected {recall['hits']}/{recall['n']} reviewed CUAD spans with "
                        f"{metric(row, 'annotation_projection_precision')} exact-span precision.")
    rows += ["", "These outcomes separate query expressibility and test fixture assertions from review of "
             "real business relationships. Candidate projection may improve query recall by asserting "
             "relationships without validated evidence. The strict projection is the deployable comparison.", ""]
    rows += ["## Drift and remedies", ""]
    drift = e.get("drift", {}).get("summaries", {})
    if drift:
        rows += ["| Treatment | Precision | Recall | F1 | FP | FN including positive deferrals | Exact action |",
                 "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for name, row in drift.items():
            scores = row["drift"]
            c = scores["counts"]
            rows.append(f"| {name} | {metric(scores,'precision')} | {metric(scores,'recall')} | "
                        f"{metric(scores,'f1')} | {c['fp']} | {c['fn'] + c['abstained_positive']} | "
                        f"{metric(scores,'remediation_accuracy')} |")
        rows += ["", "| Treatment | Restart reduction | Work preserved | Recomputed units | Wasted units | Completed | Correct output |",
                 "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for name, row in e.get("remediation", {}).get("summaries", {}).items():
            toy = row["toy_workload"]
            rows.append(f"| {name} | {metric(row,'restart_reduction')} | {metric(row,'preserved_work')} | "
                        f"{toy['recomputed_units']} | {toy['wasted_recompute_units']} | "
                        f"{metric(row,'task_completion')} | {metric(row,'output_correctness')} |")
        numeric = e.get("drift", {}).get("proposal_numeric_threshold_replay", {})
        rows += ["", f"The original numeric thresholds against the same held-out action labels: "
                 f"{metric(numeric,'accuracy')}. "
                 "The work-preservation and correctness measurements are outcomes of an executable toy task. "
                 "They do not measure real LLM task completion or economic savings.", ""]
    rows += ["## Scalability, determinism, and incomplete context", "",
             "| Latency stage | Workload | n | Median ms | p95 ms | Max ms |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for item in data["timing_summary"]:
        if item["stage"] not in {"local_drift", "git_to_patch", "git_baseline_publication",
                                 "live_cuad_single_prompt"} and not item["stage"].startswith("extraction_"):
            continue
        rows.append(f"| {item['stage']} | {item['workload']} | {item['n']} | {item['median_ms']:.2f} | "
                    f"{item['p95_ms']:.2f} | {item['maximum_ms']:.2f} |")
    by_size = defaultdict(list)
    sizes = e.get("scalability", {}).get("extraction_samples", [])
    if isinstance(sizes, list):
        for row in sizes:
            by_size[row["per_module_cap"], row["mode"]].append(row)
    if by_size:
        rows += ["", "| Per-module file cap | Phase | RDF triples | Median input MiB/s | Peak RSS MiB |",
                 "| ---: | --- | ---: | ---: | ---: |"]
        for (size, phase), values in sorted(by_size.items()):
            triples = sum(values[0]["outputs"].values())
            rate = median(row["bytes_per_second"] for row in values) / 1024**2
            peak = max(row["peak_bytes"] for row in values) / 1024**2
            rows.append(f"| {size} | {phase} | {triples:,} | {rate:.3f} | {peak:.1f} |")
    deterministic = e.get("determinism", {})
    graph_hashes = deterministic.get("deterministic_extraction", {})
    verdicts = deterministic.get("verdicts", {})
    repeat = deterministic.get("live_llm_repeatability", {})
    rows += ["", f"Canonical RDF equality was {graph_hashes.get('identical', 'unavailable')} over "
             f"{len(graph_hashes.get('runs', []))} clean fixture extractions. Verdict hash equality was "
             f"{verdicts.get('identical', 'unavailable')} over {len(verdicts.get('verdict_hashes', []))} decisions. "
             f"The separately repeated live-provider probe had {repeat.get('successful', 0)} successful replies "
             f"and an identical-decision verdict of {repeat.get('identical', 'unavailable')}.", ""]
    observed = [row["seconds"] for row in repeat.get("runs", [])
                if row.get("seconds") is not None and not row["failed"]]
    if observed:
        rows += [f"The uncached single-prompt runs took a median {median(observed):.2f} s and reached "
                 f"a maximum of {max(observed):.2f} s. These include provider inference and local scorer overhead.", ""]
    partial = e.get("incomplete_context", {}).get("summaries", [])
    if partial:
        rows += ["| Missing context | Detector | Coverage | F1 | Exact remediation |",
                 "| ---: | --- | ---: | ---: | ---: |"]
        for row in sorted((row for row in partial if row["pattern"] == "all"),
                          key=lambda row: (row["level"], row["method"] == "improved")):
            rows.append(f"| {row['level']}% | {row['method']} | {metric(row,'decision_coverage')} | "
                        f"{metric(row,'f1')} | {metric(row,'overall_remediation_accuracy')} |")
    rows += ["", "## Research targets", "",
             "| Target | Observed scope and decision |", "| --- | --- |"]
    if ofbiz.get("aggregate"):
        rows += [f"| Deterministic coverage above 95% | {metric(ofbiz['aggregate'],'coverage')} on scored declarations. "
                 "Full manual coverage remains unverified. |",
                 f"| Full three-module extraction below five minutes | {checks(ofbiz['cold']['wall_seconds'] < 300 and not ofbiz['cold']['errors'])} "
                 f"at {ofbiz['cold']['wall_seconds']:.2f} s. |"]
    else:
        rows += ["| Deterministic coverage and extraction time | Unverified for the complete corpus in this run. |"]
    rows += ["| Probabilistic accuracy above 80% and corroboration above 60% | Unverified for open-ended business facts. |"]
    strict = graph.get("metrics", {}).get("strict_verified", {}).get("query_accuracy", {})
    if strict.get("n"):
        rows.append(f"| At least 9/10 SPARQL questions | {checks(strict['hits'] >= 9)} on strict synthetic projection, "
                    f"{strict['hits']}/{strict['n']}. |")
    wall = timing(data, "git_to_patch")
    local = timing(data, "local_drift", "500")
    rows.append(f"| Drift report below 500 ms | Local median {milliseconds(local.get('median_ms'))} ms at the "
                f"500-triple target. Separate Git-to-patch median {milliseconds(wall.get('median_ms'))} ms "
                "on the Git fixture. |")
    if drift:
        complete = drift["complete"]["drift"]
        own = e.get("remediation", {}).get("summaries", {}).get("complete", {})
        rows += [f"| Restart reduction above 90% | {metric(own,'restart_reduction')} on the authored workload. |",
                 f"| Zero false positives and correct remediation | {complete['counts']['fp']} false positives. "
                 f"Exact action agreement {metric(complete,'remediation_accuracy')}. |"]
    rows.append(f"| Identical hashes over 30 repeated verdicts | "
                f"{checks(verdicts.get('identical') and len(verdicts.get('verdict_hashes', [])) == 30)} on the fixed fixture. |")
    if data.get("failures"):
        rows += ["", "## Execution failures", ""]
        rows += [f"- **{name}** {reason}" for name, reason in data["failures"].items()]
    rows += ["", "The next validation step is independent review of real business facts and bridge edges, "
             "plus reproduction on SEC source exports and real agent tasks. Reported rates are descriptive "
             "for the evaluated units. Repeated masks and inputs share scenario-level dependence.", ""]
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(render(json.loads(args.results.read_text(encoding="utf-8"))), encoding="utf-8")


if __name__ == "__main__":
    main()
