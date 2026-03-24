from __future__ import annotations

import json
import re
from loguru import logger

from src.models.canonical import CanonicalActivity, CanonicalFieldValue, CandidateChunk, FieldStatus
from src.utils.structured_llm import complete_structured_json


ACTIVITY_TERMS = {
    "peroxidase-like": [r"\bperoxidase-like\b", r"\bperoxidase\b", r"\bpod\b"],
    "catalase-like": [r"\bcatalase-like\b", r"\bcatalase\b", r"\bcat\b"],
    "sod-like": [r"\bsod-like\b", r"\bsuperoxide dismutase\b", r"\bsod\b"],
    "oxidase-like": [r"\boxidase-like\b", r"\boxidase activity\b", r"\boxidase mimick(?:ing)?\b", r"\boxd\b"],
}

SUBSTRATE_TERMS = ["TMB", "ABTS", "OPD", "H2O2"]
APPLICATION_TERMS = {
    "biosensor": ["biosensor", "detection", "colorimetric assay"],
    "therapy": ["therapy", "therapeutic", "tumor treatment"],
    "imaging": ["imaging", "fluorescence imaging", "photoacoustic"],
    "antibacterial": ["antibacterial", "bacterial", "sterilization"],
}


def _heuristic_activity_payload(
    activity_candidates: list[CandidateChunk],
    substrate_candidates: list[CandidateChunk],
    application_candidates: list[CandidateChunk] | None,
) -> dict:
    text_candidates = activity_candidates + substrate_candidates + (application_candidates or [])
    enzyme_hits: list[tuple[str, str]] = []
    for candidate in text_candidates:
        lower = candidate.text.lower()
        for label, terms in ACTIVITY_TERMS.items():
            if any(re.search(term, lower) for term in terms):
                enzyme_hits.append((label, candidate.candidate_id))
    enzyme_value = None
    enzyme_status = FieldStatus.NOT_REPORTED.value
    enzyme_evidence_ids: list[str] = []
    unique_enzyme_labels = list(dict.fromkeys(label for label, _ in enzyme_hits))
    label_priority = {
        "oxidase-like": 4,
        "peroxidase-like": 3,
        "catalase-like": 2,
        "sod-like": 1,
    }
    if len(unique_enzyme_labels) == 1:
        enzyme_value = unique_enzyme_labels[0]
        enzyme_status = FieldStatus.REPORTED.value
        enzyme_evidence_ids = [candidate_id for label, candidate_id in enzyme_hits if label == enzyme_value][:1]
    elif len(unique_enzyme_labels) > 1:
        ranked = sorted(unique_enzyme_labels, key=lambda item: label_priority.get(item, 0), reverse=True)
        enzyme_value = ranked[0]
        enzyme_status = FieldStatus.CONFLICTED.value
        enzyme_evidence_ids = [candidate_id for label, candidate_id in enzyme_hits if label in ranked[:2]][:2]

    substrate_value = None
    substrate_status = FieldStatus.NOT_REPORTED.value
    substrate_evidence_ids: list[str] = []
    for candidate in substrate_candidates + activity_candidates:
        upper = candidate.text.upper()
        for label in SUBSTRATE_TERMS:
            if label in upper:
                substrate_value = label
                substrate_status = FieldStatus.REPORTED.value
                substrate_evidence_ids = [candidate.candidate_id]
                break
        if substrate_value:
            break

    application_value = None
    application_status = FieldStatus.NOT_REPORTED.value
    application_evidence_ids: list[str] = []
    for candidate in application_candidates or []:
        lower = candidate.text.lower()
        for label, terms in APPLICATION_TERMS.items():
            if any(term in lower for term in terms):
                application_value = label
                application_status = FieldStatus.REPORTED.value
                application_evidence_ids = [candidate.candidate_id]
                break
        if application_value:
            break

    return {
        "enzyme_mimicking": enzyme_value,
        "enzyme_mimicking_status": enzyme_status,
        "enzyme_mimicking_evidence_ids": enzyme_evidence_ids,
        "substrate": substrate_value,
        "substrate_status": substrate_status,
        "substrate_evidence_ids": substrate_evidence_ids,
        "application_field": application_value,
        "application_field_status": application_status,
        "application_field_evidence_ids": application_evidence_ids,
        "confidence": 0.35 if any([enzyme_value, substrate_value, application_value]) else 0.15,
    }


def extract_activity_fields(
    paper_id: str,
    entity_context: dict,
    activity_candidates: list[CandidateChunk],
    substrate_candidates: list[CandidateChunk],
    application_candidates: list[CandidateChunk] | None,
    llm_client=None,
) -> dict:
    payload = [
        {
            "candidate_id": candidate.candidate_id,
            "source_type": candidate.source_type.value,
            "page": candidate.page,
            "section": candidate.section,
            "text": candidate.text[:1200],
        }
        for candidate in [*activity_candidates, *substrate_candidates, *(application_candidates or [])]
    ]
    prompt = f"""你是纳米酶文献信息抽取器。只允许根据候选证据抽取，不允许猜测。
返回 JSON：
{{
  "enzyme_mimicking": "POD|CAT|SOD|OXD|null",
  "enzyme_mimicking_status": "reported|not_reported|ambiguous|conflicted",
  "enzyme_mimicking_evidence_ids": ["candidate_id"],
  "substrate": "字符串或null",
  "substrate_status": "reported|not_reported|ambiguous|conflicted",
  "substrate_evidence_ids": ["candidate_id"],
  "application_field": "biosensor|therapy|imaging|antibacterial|null",
  "application_field_status": "reported|not_reported|ambiguous",
  "application_field_evidence_ids": ["candidate_id"],
  "confidence": 0.0
}}
实体上下文：
{json.dumps(entity_context, ensure_ascii=False)}
候选证据：
{json.dumps(payload, ensure_ascii=False)}
"""
    mode = llm_client.get("mode") if isinstance(llm_client, dict) else None
    if mode == "heuristic_only":
        extracted = _heuristic_activity_payload(activity_candidates, substrate_candidates, application_candidates)
    elif mode == "strict_llm":
        extracted = complete_structured_json(prompt, expected="object", temperature=0.0)
    else:
        try:
            extracted = complete_structured_json(prompt, expected="object", temperature=0.0)
        except Exception as exc:
            logger.warning(f"[activity_extractor] fallback to heuristic extraction: {exc}")
            extracted = _heuristic_activity_payload(activity_candidates, substrate_candidates, application_candidates)
    activity = CanonicalActivity(
        activity_id="act_001",
        entity_id="ent_001",
        enzyme_mimicking=CanonicalFieldValue(
            value=extracted.get("enzyme_mimicking"),
            status=FieldStatus(extracted.get("enzyme_mimicking_status") or FieldStatus.NOT_REPORTED.value),
            confidence=float(extracted.get("confidence") or 0.0),
            evidence_ids=extracted.get("enzyme_mimicking_evidence_ids") or [],
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in activity_candidates
                    if candidate.candidate_id in (extracted.get("enzyme_mimicking_evidence_ids") or [])
                }
            ),
        ),
        substrate=CanonicalFieldValue(
            value=extracted.get("substrate"),
            status=FieldStatus(extracted.get("substrate_status") or FieldStatus.NOT_REPORTED.value),
            confidence=float(extracted.get("confidence") or 0.0),
            evidence_ids=extracted.get("substrate_evidence_ids") or [],
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in substrate_candidates
                    if candidate.candidate_id in (extracted.get("substrate_evidence_ids") or [])
                }
            ),
        ),
        application_field=CanonicalFieldValue(
            value=extracted.get("application_field"),
            status=FieldStatus(extracted.get("application_field_status") or FieldStatus.NOT_REPORTED.value),
            confidence=float(extracted.get("confidence") or 0.0),
            evidence_ids=extracted.get("application_field_evidence_ids") or [],
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in (application_candidates or [])
                    if candidate.candidate_id in (extracted.get("application_field_evidence_ids") or [])
                }
            ),
        ),
    )
    return {
        "activities": [activity],
        "used_candidates": (
            activity.enzyme_mimicking.evidence_ids
            + activity.substrate.evidence_ids
            + (activity.application_field.evidence_ids if activity.application_field else [])
        ),
    }
