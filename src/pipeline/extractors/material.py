from __future__ import annotations

import json
import re
from loguru import logger

from src.models.canonical import CanonicalEntity, CanonicalFieldValue, CandidateChunk, FieldStatus
from src.utils.structured_llm import complete_structured_json


def _rule_based_role_hint(candidates: list[CandidateChunk]) -> str:
    combined = " ".join(candidate.text.lower() for candidate in candidates)
    if any(term in combined for term in ("as control", "control group", "used as control", "control sample")):
        return "control"
    if any(term in combined for term in ("hrp", "reference enzyme", "commercial enzyme")):
        return "reference"
    return "primary"


def _build_material_prompt(material_candidates: list[CandidateChunk], role_candidates: list[CandidateChunk]) -> str:
    role_hint = _rule_based_role_hint(role_candidates)
    payload = [
        {
            "candidate_id": candidate.candidate_id,
            "source_type": candidate.source_type.value,
            "page": candidate.page,
            "section": candidate.section,
            "text": candidate.text[:1200],
        }
        for candidate in [*material_candidates, *role_candidates]
    ]
    return f"""你是纳米酶文献信息抽取器。只允许根据候选证据抽取，不允许猜测。
返回 JSON：
{{
  "nanozyme_type": "字符串或null",
  "nanozyme_type_status": "reported|not_reported|ambiguous",
  "nanozyme_type_evidence_ids": ["candidate_id"],
  "role": "primary|control|reference|null",
  "role_status": "reported|not_reported|ambiguous|conflicted",
  "role_evidence_ids": ["candidate_id"],
  "confidence": 0.0
}}

role 默认规则提示：{role_hint}
候选证据：
{json.dumps(payload, ensure_ascii=False)}
"""


SPECIFIC_ENTITY_PATTERNS = [
    (re.compile(r"(?:reduced\s+mnco2o4|\br-?mnco2o4\b).{0,40}?nanotubes?", re.IGNORECASE), "R-MnCo2O4 nanotubes"),
    (re.compile(r"\bmnco2o4\b.{0,20}?nanotubes?", re.IGNORECASE), "MnCo2O4 nanotubes"),
]

GENERIC_NANOZYME_PATTERNS = [
    "Fe3O4",
    "CeO2",
    "MnO2",
    "Co3O4",
    "CuO",
    "V2O5",
    "Pt",
    "Au",
]


def _extract_formula_phrase(text: str) -> str | None:
    for pattern, canonical in SPECIFIC_ENTITY_PATTERNS:
        if pattern.search(text):
            return canonical
    match = re.search(r"\b([A-Z][a-z]?\d*(?:[A-Z][a-z]?\d*)+)\b", text)
    if match:
        return match.group(1)
    return None


def _heuristic_material_payload(material_candidates: list[CandidateChunk], role_candidates: list[CandidateChunk]) -> dict:
    best_match: tuple[str, str, float] | None = None
    for candidate in material_candidates:
        lower = candidate.text.lower()
        specific = _extract_formula_phrase(candidate.text)
        if specific:
            score = 3.0 if "mnco2o4" in specific.lower() else 1.0
            if "oxygen vacanc" in lower or "reduced mnco2o4" in lower or "r-mnco2o4" in lower or "rmnco2o4" in lower:
                score += 2.0
            if "nanotube" in lower:
                score += 1.0
            if best_match is None or score > best_match[2]:
                best_match = (specific, candidate.candidate_id, score)
                continue
        for formula in GENERIC_NANOZYME_PATTERNS:
            if formula.lower() in lower and any(token in lower for token in ("nanozyme", "nanoparticle", "nanotube", "substrate")):
                score = 0.8
                if best_match is None or score > best_match[2]:
                    best_match = (formula, candidate.candidate_id, score)
    if best_match:
        evidence_ids = [best_match[1]]
        return {
            "nanozyme_type": best_match[0],
            "nanozyme_type_status": FieldStatus.REPORTED.value,
            "nanozyme_type_evidence_ids": evidence_ids,
            "role": _rule_based_role_hint(role_candidates),
            "role_status": FieldStatus.REPORTED.value,
            "role_evidence_ids": evidence_ids,
            "confidence": 0.78 if "mnco2o4" in best_match[0].lower() else 0.45,
        }
    return {
        "nanozyme_type": None,
        "nanozyme_type_status": FieldStatus.NOT_REPORTED.value,
        "nanozyme_type_evidence_ids": [],
        "role": _rule_based_role_hint(role_candidates),
        "role_status": FieldStatus.REPORTED.value,
        "role_evidence_ids": [],
        "confidence": 0.2,
    }


def extract_material_fields(
    paper_id: str,
    material_candidates: list[CandidateChunk],
    role_candidates: list[CandidateChunk],
    llm_client=None,
) -> dict:
    prompt = _build_material_prompt(material_candidates, role_candidates)
    mode = llm_client.get("mode") if isinstance(llm_client, dict) else None
    if mode == "heuristic_only":
        payload = _heuristic_material_payload(material_candidates, role_candidates)
    elif mode == "strict_llm":
        payload = complete_structured_json(prompt, expected="object", temperature=0.0)
    else:
        try:
            payload = complete_structured_json(prompt, expected="object", temperature=0.0)
        except Exception as exc:
            logger.warning(f"[material_extractor] fallback to heuristic extraction: {exc}")
            payload = _heuristic_material_payload(material_candidates, role_candidates)
    nanozyme_status = FieldStatus(payload.get("nanozyme_type_status") or FieldStatus.NOT_REPORTED.value)
    role_status = FieldStatus(payload.get("role_status") or FieldStatus.REPORTED.value)
    entity = CanonicalEntity(
        entity_id="ent_001",
        nanozyme_type=CanonicalFieldValue(
            value=payload.get("nanozyme_type"),
            status=nanozyme_status,
            confidence=float(payload.get("confidence") or 0.0),
            evidence_ids=payload.get("nanozyme_type_evidence_ids") or [],
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in material_candidates
                    if candidate.candidate_id in (payload.get("nanozyme_type_evidence_ids") or [])
                }
            ),
        ),
        role=CanonicalFieldValue(
            value=payload.get("role") or _rule_based_role_hint(role_candidates),
            status=role_status,
            confidence=float(payload.get("confidence") or 0.0),
            evidence_ids=payload.get("role_evidence_ids") or [],
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in role_candidates
                    if candidate.candidate_id in (payload.get("role_evidence_ids") or [])
                }
            ),
        ),
    )
    return {"entities": [entity], "used_candidates": entity.nanozyme_type.evidence_ids + entity.role.evidence_ids}
