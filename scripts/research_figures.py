"""Dependency-free vector figures from exported research results."""

from html import escape
from statistics import median


def plots(path, title, ylabel, xlabels, series, *, lines=False):
    if not series or not xlabels:
        return
    colors = ("#245a81", "#bd580f", "#29765a", "#7350a2")
    width, height = 900, 460
    left, top, chart_width, chart_height = 94, 75, 770, 245
    values = [value for _, row in series for value in row if value is not None]
    scale = max(values, default=0) * 1.15 or 1

    def text(x, y, value, **attrs):
        style = " ".join(f'{key.replace("_", "-")}="{val}"' for key, val in attrs.items())
        return f'<text x="{x:.1f}" y="{y:.1f}" {style}>{escape(str(value))}</text>'

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img">',
             f"<title>{escape(title)}</title>",
             '<rect width="100%" height="100%" fill="white"/>',
             '<g font-family="Arial, sans-serif" fill="#202d39">',
             text(36, 37, title, font_size=21, font_weight="bold"),
             text(left, 63, ylabel, font_size=12)]
    baseline = top + chart_height
    for i in range(5):
        y = baseline - i * chart_height / 4
        parts += [f'<path d="M{left},{y} h{chart_width}" stroke="#d4dbe2"/>',
                  text(left-10, y+4, f"{i*scale/4:.2f}".rstrip("0").rstrip("."), text_anchor="end", font_size=11)]
    spacing = chart_width / len(xlabels)
    centers = [left + spacing * (i + .5) for i in range(len(xlabels))]
    for center, label in zip(centers, xlabels):
        parts.append(text(center, baseline+23, label, text_anchor="middle", font_size=12))
    bar_width = min(48, spacing / (len(series) + 1))
    for index, (name, row) in enumerate(series):
        color = colors[index % len(colors)]
        legend_x = 100 + (index % 3) * 260
        legend_y = 374 + 26 * (index // 3)
        parts += [f'<rect x="{legend_x}" y="{legend_y-9}" width="12" height="12" fill="{color}"/>',
                  text(legend_x+19, legend_y+1, name, font_size=12)]
        points = []
        for center, value in zip(centers, row):
            if value is None:
                continue
            y = baseline - chart_height * value / scale
            if lines:
                points.append(f"{center:.1f},{y:.1f}")
                parts.append(f'<circle cx="{center:.1f}" cy="{y:.1f}" r="4" fill="{color}"/>')
            else:
                x = center + (index - len(series)/2) * bar_width
                parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_width-2:.1f}" height="{baseline-y:.1f}" fill="{color}"/>')
        if lines and len(points) > 1:
            parts.append(f'<polyline points="{" ".join(points)}" stroke="{color}" stroke-width="2" fill="none"/>')
    path.write_text("\n".join(parts + ["</g></svg>"]) + "\n", encoding="utf-8")


def figures(out, data):
    experiments = data["experiments"]
    ablation = experiments.get("ablation", {}).get("controlled_replay", {}).get("results", {})
    if ablation:
        plots(out/"ablation.svg", "Extraction ablation on synthetic replay", "Percent of judged claims or gold facts",
              ["Deterministic", "LLM replay", "Hybrid ungated", "Hybrid complete"],
              [(key.title(), [100 * row[key]["value"] if row[key]["value"] is not None else None
                              for row in ablation.values()]) for key in ("correctness", "coverage")])
    remediation = experiments.get("remediation", {}).get("summaries", {})
    if remediation:
        plots(out/"remediation.svg", "Remediation comparison on authored changes", "Percent of tasks or prior work units",
              ["Restart all", "File only", "Untyped", "Typed ungraded", "Complete"],
              [(key.replace("_", " ").title(), [100 * row[key]["value"] for row in remediation.values()])
               for key in ("restart_reduction", "preserved_work", "output_correctness")])
    summary = data["timing_summary"]
    local = sorted((row for row in summary if row["stage"] == "local_drift"), key=lambda row: int(row["workload"]))
    if local:
        plots(out/"drift_latency.svg", "Local drift latency by target RDF size", "Milliseconds",
              [row["workload"] for row in local],
              [(key.removesuffix("_ms").title(), [row[key] for row in local])
               for key in ("median_ms", "p95_ms", "maximum_ms")], lines=True)
    samples = experiments.get("scalability", {}).get("extraction_samples", [])
    if isinstance(samples, list) and samples:
        sizes = sorted({row["per_module_cap"] for row in samples})
        labels = [str(next(sum(row["outputs"].values()) for row in samples if row["per_module_cap"] == size))
                  for size in sizes]
        for filename, title, field, unit, divisor in (
                ("extraction_latency.svg", "OFBiz subset extraction latency", "wall_seconds", "Seconds", 1),
                ("extraction_memory.svg", "OFBiz subset peak memory", "peak_bytes", "MiB", 1024**2)):
            plots(out/filename, title, unit + " by median over repetitions", labels,
                  [(stage.title(), [median(row[field] for row in samples
                                           if row["per_module_cap"] == size and row["mode"] == stage) / divisor
                                    for size in sizes]) for stage in ("cold", "warm", "incremental")],
                  lines=True)
