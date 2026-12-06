"""Artifact writers and human-readable Markdown opportunity report."""

import json
from pathlib import Path
from typing import Any

from .schemas import (
    ComparisonMatrix,
    CompetitorProfile,
    EvaluationReport,
    Evidence,
    Opportunity,
    ProductInput,
    RunManifest,
)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def render_markdown_report(
    product: ProductInput,
    manifest: RunManifest,
    profiles: list[CompetitorProfile],
    matrix: ComparisonMatrix,
    active: list[Opportunity],
    research: list[Opportunity],
    rejected: list[Opportunity],
    evidence: list[Evidence],
) -> str:
    lines: list[str] = [
        f"# Growth Gap Report: {product.name} ({product.market})",
        "",
        f"- **Run ID:** `{manifest.run_id}`",
        f"- **Goal:** {product.goal}",
        f"- **Budget:** {product.cash_budget} {product.budget_currency} | **Available effort:** {product.available_hours}h",
        f"- **Model:** `{manifest.llm_provider}:{manifest.llm_model}` | **Search:** `{manifest.search_provider}` | **Pages fetched:** {manifest.pages_fetched} | **LLM calls:** {manifest.llm_calls_used}",
        "",
        "## 1. Confirmed Competitors",
        "",
    ]

    if not profiles:
        lines.append("_No confirmed competitors analyzed._")
    else:
        for prof in profiles:
            lines.append(f"- **{prof.name}** (`{prof.competitor_id}`, {prof.type}) — {prof.url}")

    lines.extend(["", "## 2. Comparison Matrix", ""])
    entities = list(matrix.rows.keys())
    header = "| Dimension | " + " | ".join(entities) + " |"
    sep = "|---|" + "|".join(["---"] * len(entities)) + "|"
    lines.extend([header, sep])
    for dim in matrix.dimensions:
        cells = []
        for ent in entities:
            cell = matrix.rows[ent].get(dim)
            if cell is None or not cell.value:
                cells.append("unknown")
            else:
                refs = f" [{','.join(cell.evidence_ids)}]" if cell.evidence_ids else ""
                cells.append(f"{cell.value.replace('|', '/')}{refs}")
        lines.append(f"| {dim} | " + " | ".join(cells) + " |")

    lines.extend(["", "## 3. Ranked Organic Opportunities", ""])
    if not active:
        lines.append("_No qualified or review-ready opportunities met evidence gates._")
    else:
        for idx, opp in enumerate(active, start=1):
            exp = opp.experiment
            lines.extend(
                [
                    f"### {idx}. [{opp.opportunity_id}] {opp.hypothesis}",
                    f"- **Status:** `{opp.status}` | **Score:** {opp.priority_score} (I={opp.impact}, C={opp.confidence}, E={opp.ease})",
                    f"- **Gap type:** {opp.gap_type} | **Channel:** {opp.channel} | **Audience:** {opp.audience}",
                    f"- **Observation evidence:** {', '.join(opp.evidence_ids) or 'none'}",
                    f"- **Demand evidence:** {', '.join(opp.demand_evidence_ids) or 'none'}",
                    f"- **Product fit:** {opp.product_fit}",
                    f"- **Experiment:** {exp.action} ({exp.estimated_hours}h, {exp.cash_cost} {exp.currency}, {exp.observation_days}d window, tracking `{exp.tracking_id}`)",
                    f"- **Metrics:** Primary = {exp.primary_metric}; Leading = {exp.leading_metric}",
                    "",
                ]
            )

    if research:
        lines.extend(["## 4. Research Queue (Confidence < 3 or Missing Demand)", ""])
        for opp in research:
            lines.append(
                f"- **{opp.opportunity_id}** (score={opp.priority_score}, C={opp.confidence}): "
                f"{opp.hypothesis} — _{'; '.join(opp.limitations) or 'Needs validation'}_"
            )
        lines.append("")

    if rejected:
        lines.extend(["## 5. Rejected Hypotheses", ""])
        for opp in rejected:
            lines.append(f"- **{opp.opportunity_id}**: {opp.hypothesis} — _{'; '.join(opp.limitations)}_")
        lines.append("")

    lines.extend(["## 6. Evidence Index & Limitations", ""])
    for ev in evidence:
        lines.append(f"- `{ev.evidence_id}` ({ev.entity_id}, {ev.source_type}): {ev.source_url}")
    if manifest.collection_errors:
        lines.extend(["", "### Collection Errors", ""])
        for err in manifest.collection_errors:
            lines.append(f"- `{err.entity_id}` {err.url}: {err.reason}")
    if manifest.limitations:
        lines.extend(["", "### Run Limitations", ""])
        for lim in manifest.limitations:
            lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


def write_run_artifacts(
    run_dir: Path,
    product: ProductInput,
    manifest: RunManifest,
    evidence: list[Evidence],
    profiles: list[CompetitorProfile],
    matrix: ComparisonMatrix,
    active: list[Opportunity],
    research: list[Opportunity],
    rejected: list[Opportunity],
    evaluation: EvaluationReport | None = None,
) -> dict[str, Path]:
    run_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    p_manifest = run_dir / "manifest.json"
    _write_json(p_manifest, manifest.model_dump(mode="json"))
    paths["manifest"] = p_manifest

    p_evidence = run_dir / "evidence.jsonl"
    p_evidence.write_text(
        "\n".join(json.dumps(ev.model_dump(mode="json"), ensure_ascii=False) for ev in evidence) + ("\n" if evidence else ""),
        encoding="utf-8",
    )
    paths["evidence"] = p_evidence

    p_comp = run_dir / "competitors.json"
    _write_json(p_comp, [p.model_dump(mode="json") for p in profiles])
    paths["competitors"] = p_comp

    p_matrix = run_dir / "comparison.json"
    _write_json(p_matrix, matrix.model_dump(mode="json"))
    paths["comparison"] = p_matrix

    p_opps = run_dir / "opportunities.json"
    _write_json(
        p_opps,
        {
            "active": [o.model_dump(mode="json") for o in active],
            "research_queue": [o.model_dump(mode="json") for o in research],
            "rejected": [o.model_dump(mode="json") for o in rejected],
        },
    )
    paths["opportunities"] = p_opps

    p_md = run_dir / "report.md"
    p_md.write_text(
        render_markdown_report(product, manifest, profiles, matrix, active, research, rejected, evidence),
        encoding="utf-8",
    )
    paths["report"] = p_md

    if evaluation is not None:
        p_eval = run_dir / "evaluation.json"
        _write_json(p_eval, evaluation.model_dump(mode="json"))
        paths["evaluation"] = p_eval

    return paths
