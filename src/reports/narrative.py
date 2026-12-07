"""Narrative generator for ExecutiveReport (INR & DD-MM-YYYY) — LLM writes prose ONLY around locked computed values."""
from __future__ import annotations

import json
from typing import Optional

from pydantic import BaseModel, Field

from src.llm.client import BaseLLMClient
from src.llm.prompt_templates import (
    REPORT_NARRATIVE_SYSTEM_PROMPT,
    render_report_narrative_user_prompt,
)
from src.reports.validator import NumericConsistencyError, find_ungrounded_numbers
from src.schemas.executive_report import ExecutiveReport
from src.utils.formatting import format_indian_date, format_inr


class ExecutiveNarrativeBundle(BaseModel):
    executive_summary_narrative: str = Field(
        ...,
        description="3-5 line plain-English executive summary in INR (₹) and DD-MM-YYYY dates using ONLY numbers and dates from the provided JSON.",
    )
    delay_narrative: str = Field(
        ...,
        description="2-4 line plain-English explanation of what is delaying the project and why, separating known causes from suspected causes needing human review.",
    )
    forecast_narrative: str = Field(
        ...,
        description="2-3 line plain-English answer to whether the project will finish on time, citing the exact earliest/likely/latest finish range (DD-MM-YYYY) and recommended recovery scenario in INR.",
    )


def build_deterministic_narrative(report: ExecutiveReport) -> ExecutiveNarrativeBundle:
    """Guaranteed 100%-consistent fallback narrative constructed purely from computed ExecutiveReport fields (INR, DD-MM-YYYY)."""
    c = report.cover
    cb = report.cost_and_budget
    wk = report.work_completed
    known = report.delay_analysis.known_causes
    suspected = report.delay_analysis.suspected_causes
    past_due = report.materials_status.past_safe_order_alerts
    rec_scen = report.finish_forecast.scenarios[1] if len(report.finish_forecast.scenarios) > 1 else report.finish_forecast.scenarios[0]

    lead = known[0] if known else None
    lead_phrase = (
        f"The primary schedule driver is {lead.material_or_equipment} ({lead.delay_id}), currently forecast "
        f"{lead.days_late} days late ({format_indian_date(lead.forecast_range.earliest)} to {format_indian_date(lead.forecast_range.latest)})."
        if lead
        else "No critical-path delays are currently recorded."
    )
    past_phrase = (
        f" In addition, {len(past_due)} yet-to-buy item ({past_due[0].material_id}) is already "
        f"{past_due[0].days_past_safe_order} days past its latest safe order date ({format_indian_date(past_due[0].latest_safe_order_date)})."
        if past_due
        else ""
    )

    exec_sum = (
        f"{report.meta.project_name} stands at {wk.overall_actual_pct:.1f}% complete versus {wk.overall_planned_pct:.1f}% "
        f"planned ({wk.variance_pct:+.1f}%) as of {format_indian_date(report.meta.report_date)}, with verdict {c.verdict}. "
        f"Forecast completion ranges from {format_indian_date(c.forecast_finish_range.earliest)} to {format_indian_date(c.forecast_finish_range.latest)} "
        f"(likely {format_indian_date(c.forecast_finish_range.likely)}, +{c.forecast_delay_days_likely} days vs. contract {format_indian_date(c.contract_finish_date)}). "
        f"{lead_phrase} Committed POs total {format_inr(cb.committed_inr)} with {format_inr(cb.spent_to_date_inr)} paid against "
        f"the {format_inr(cb.total_budget_inr)} budget excl. GST (forecast final cost {format_inr(cb.forecast_at_completion_inr)}).{past_phrase}"
    )

    delay_text = (
        f"Amber verified {len(known)} known delay causes across critical-path procurement and flagged "
        f"{len(suspected)} suspected cause(s) below confidence threshold for human review. "
        f"{lead_phrase} Executing the top recovery actions recovers up to {rec_scen.recovered_days} days."
    )

    fc_text = (
        f"Direct answer: {report.finish_forecast.direct_answer} under current conditions — forecast completion is "
        f"{format_indian_date(c.forecast_finish_range.earliest)} to {format_indian_date(c.forecast_finish_range.latest)} "
        f"(likely {format_indian_date(c.forecast_finish_range.likely)}, {int(c.forecast_finish_range.confidence * 100)}% confidence) "
        f"against contract finish {format_indian_date(c.contract_finish_date)}. "
        f"Under {rec_scen.name}, incremental cost of {format_inr(rec_scen.incremental_cost_inr)} (excl. GST) recovers "
        f"{rec_scen.recovered_days} days, tightening the finish range to "
        f"{format_indian_date(rec_scen.finish_range.earliest)} through {format_indian_date(rec_scen.finish_range.latest)}."
    )

    return ExecutiveNarrativeBundle(
        executive_summary_narrative=exec_sum,
        delay_narrative=delay_text,
        forecast_narrative=fc_text,
    )


def _locked_facts_payload(report: ExecutiveReport) -> dict:
    cb = report.cost_and_budget
    return {
        "project_name": report.meta.project_name,
        "currency": "INR (excl. GST)",
        "report_date": format_indian_date(report.meta.report_date),
        "verdict": report.cover.verdict,
        "contract_finish_date": format_indian_date(report.cover.contract_finish_date),
        "forecast_finish_range": {
            "earliest": format_indian_date(report.cover.forecast_finish_range.earliest),
            "likely": format_indian_date(report.cover.forecast_finish_range.likely),
            "latest": format_indian_date(report.cover.forecast_finish_range.latest),
            "confidence_pct": int(report.cover.forecast_finish_range.confidence * 100),
        },
        "forecast_delay_days": {
            "earliest": report.cover.forecast_delay_days_earliest,
            "likely": report.cover.forecast_delay_days_likely,
            "latest": report.cover.forecast_delay_days_latest,
        },
        "work_completed": {
            "planned_pct": report.work_completed.overall_planned_pct,
            "actual_pct": report.work_completed.overall_actual_pct,
            "variance_pct": report.work_completed.variance_pct,
        },
        "financials_inr_excl_gst": {
            "total_budget": format_inr(cb.total_budget_inr),
            "committed": format_inr(cb.committed_inr),
            "spent_to_date": format_inr(cb.spent_to_date_inr),
            "forecast_at_completion": format_inr(cb.forecast_at_completion_inr),
            "variance": f"{format_inr(cb.variance_inr, signed=True)} ({cb.variance_pct:+.2f}%)",
            "cost_of_delay": cb.cost_of_delay.display_text,
        },
        "known_delays": [
            {
                "delay_id": d.delay_id,
                "item": d.material_or_equipment,
                "days_late": d.days_late,
                "impact_on_finish_days": d.impact_on_finish_days,
                "forecast_range": f"{format_indian_date(d.forecast_range.earliest)} to {format_indian_date(d.forecast_range.latest)} (likely {format_indian_date(d.forecast_range.likely)})",
                "cause": d.root_cause_category,
            }
            for d in report.delay_analysis.known_causes
        ],
        "suspected_delays_needing_review": [
            {
                "delay_id": d.delay_id,
                "item": d.material_or_equipment,
                "confidence_pct": round(d.confidence * 100),
                "cause": d.root_cause_category,
            }
            for d in report.delay_analysis.suspected_causes
        ],
        "past_safe_order_alerts": [
            {
                "material_id": m.material_id,
                "item": m.item,
                "latest_safe_order_date": format_indian_date(m.latest_safe_order_date),
                "days_past_safe_order": m.days_past_safe_order,
                "cost": format_inr(m.cost_inr),
            }
            for m in report.materials_status.past_safe_order_alerts
        ],
        "scenarios": [
            {
                "name": s.name,
                "finish_earliest": format_indian_date(s.finish_range.earliest),
                "finish_likely": format_indian_date(s.finish_range.likely),
                "finish_latest": format_indian_date(s.finish_range.latest),
                "recovered_days": s.recovered_days,
                "incremental_cost": format_inr(s.incremental_cost_inr),
            }
            for s in report.finish_forecast.scenarios
        ],
    }


def populate_report_narratives(
    report: ExecutiveReport,
    *,
    llm_client: Optional[BaseLLMClient] = None,
    use_llm: bool = True,
) -> ExecutiveReport:
    """Populate the 3 narrative sections using the LLM (strictly validated) or deterministic template."""
    if not use_llm or llm_client is None:
        bundle = build_deterministic_narrative(report)
    else:
        sys_prompt = REPORT_NARRATIVE_SYSTEM_PROMPT
        user_prompt = render_report_narrative_user_prompt(_locked_facts_payload(report))

        bundle = llm_client.call_structured(
            schema=ExecutiveNarrativeBundle,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            tier="cheap",
            job_id=report.meta.job_id,
            node_name="executive_report_narrative",
        )
        bad = _check_bundle(bundle, report)
        if bad:
            repair_prompt = (
                f"{user_prompt}\n\n"
                f"VALIDATION FAILURE: Your previous narrative included unverified or forbidden token(s): {bad}. "
                f"Rewrite all 3 narrative fields using ONLY INR (₹) figures and DD-MM-YYYY dates present verbatim in the JSON above."
            )
            bundle = llm_client.call_structured(
                schema=ExecutiveNarrativeBundle,
                system_prompt=sys_prompt,
                user_prompt=repair_prompt,
                tier="cheap",
                job_id=report.meta.job_id,
                node_name="executive_report_narrative_repair",
            )
            bad_after = _check_bundle(bundle, report)
            if bad_after:
                raise NumericConsistencyError(
                    f"LLM narrative failed number-consistency check after retry: {bad_after}",
                    offending_tokens=bad_after,
                )

    report.cover.executive_summary_narrative = bundle.executive_summary_narrative
    report.delay_analysis.delay_narrative = bundle.delay_narrative
    report.finish_forecast.forecast_narrative = bundle.forecast_narrative
    return report


def _check_bundle(bundle: ExecutiveNarrativeBundle, report: ExecutiveReport) -> list[str]:
    bad: list[str] = []
    for txt in (
        bundle.executive_summary_narrative,
        bundle.delay_narrative,
        bundle.forecast_narrative,
    ):
        bad.extend(find_ungrounded_numbers(txt, report))
    return list(dict.fromkeys(bad))
