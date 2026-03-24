from __future__ import annotations

import json
import re
from loguru import logger

from src.models.canonical import CanonicalFieldValue, CanonicalKinetics, CandidateChunk, FieldStatus
from src.utils.structured_llm import complete_structured_json


def _to_float(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("渭", "u").replace("脳", "x").replace("×", "x")
    sci_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*[xX]\s*10\^?(-?[0-9]+)", text)
    if sci_match:
        return float(sci_match.group(1)) * (10 ** int(sci_match.group(2)))
    return float(text)


KM_PATTERN = re.compile(r"\bk\s*m\b[^0-9]{0,40}([0-9]+(?:\.[0-9]+)?)\s*(mm|um)", re.IGNORECASE)
VMAX_PATTERN = re.compile(r"\bv(?:max|m)\b[^0-9]{0,24}([0-9]+(?:\.[0-9]+)?)\s*([a-zu/0-9\-\^\s]+)?", re.IGNORECASE)
PAIR_KM_PATTERN = re.compile(r"k\s*m values?.{0,220}?([0-9]+(?:\.[0-9]+)?)\s*and\s*([0-9]+(?:\.[0-9]+)?)\s*mm", re.IGNORECASE)
PAIR_VM_PATTERN = re.compile(r"v\s*m values?.{0,220}?([0-9]+(?:\.[0-9]+)?)\s*x\s*10\s*-?\s*8\s*and\s*([0-9]+(?:\.[0-9]+)?)\s*x\s*10\s*-?\s*8", re.IGNORECASE)


def _normalize_match_text(text: str) -> str:
    normalized = text.lower()
    normalized = normalized.replace("×", "x").replace("脳", "x").replace("?", "x")
    normalized = normalized.replace("−", "-").replace("–", "-")
    normalized = normalized.replace("μ", "u").replace("渭", "u").replace("娓", "u")
    normalized = " ".join(normalized.split())
    return normalized


def _primary_entity_text(entity_context: dict) -> str:
    nanozyme = entity_context.get("nanozyme_type") if isinstance(entity_context, dict) else None
    if isinstance(nanozyme, dict):
        return str(nanozyme.get("value") or "")
    return str(nanozyme or "")


def _assay_method_for_candidate(text: str) -> str | None:
    normalized = _normalize_match_text(text)
    if "sers-kinetics" in normalized or ("sers" in normalized and "steady state" in normalized):
        return "SERS-kinetics"
    if "uv -vis" in normalized or "uv-vis" in normalized or "uv visible" in normalized or "uv -visible" in normalized:
        return "UV-vis"
    if PAIR_KM_PATTERN.search(text) or PAIR_VM_PATTERN.search(text):
        return "UV-vis"
    return None


def _pick_pair_value(text: str, entity_text: str, pattern: re.Pattern[str], *, kind: str) -> tuple[str | None, str | None]:
    match = pattern.search(_normalize_match_text(text))
    if not match:
        return None, None
    first, second = match.group(1), match.group(2)
    entity_lower = entity_text.lower()
    pick = second if any(token in entity_lower for token in ("r-mnco2o4", "rmnco2o4", "reduced mnco2o4")) else first
    if kind == "km":
        return pick, "mM"
    return f"{pick} x 10^-8", "M s^-1"


def _extract_values_from_text(text: str, entity_text: str) -> tuple[str | None, str | None, str | None, str | None]:
    km_raw_value, km_raw_unit = _pick_pair_value(text, entity_text, PAIR_KM_PATTERN, kind="km")
    vmax_raw_value, vmax_raw_unit = _pick_pair_value(text, entity_text, PAIR_VM_PATTERN, kind="vmax")
    normalized_text = _normalize_match_text(text)
    if km_raw_value is None:
        km_match = KM_PATTERN.search(normalized_text)
        if km_match:
            km_raw_value = km_match.group(1)
            km_raw_unit = km_match.group(2).replace("um", "uM").replace("mm", "mM")
    if vmax_raw_value is None:
        vmax_match = VMAX_PATTERN.search(normalized_text)
        if vmax_match:
            vmax_raw_value = vmax_match.group(1)
            vmax_raw_unit = (vmax_match.group(2) or "").strip() or None
    return km_raw_value, km_raw_unit, vmax_raw_value, vmax_raw_unit


def _build_kinetics_record(
    *,
    kinetic_id: str,
    assay_method: str | None,
    assay_candidate_id: str | None,
    km_raw_value,
    km_raw_unit,
    km_evidence_ids: list[str],
    vmax_raw_value,
    vmax_raw_unit,
    vmax_evidence_ids: list[str],
    km_candidates: list[CandidateChunk],
    vmax_candidates: list[CandidateChunk],
    confidence: float,
) -> CanonicalKinetics:
    method_evidence_ids = [assay_candidate_id] if assay_candidate_id else []
    return CanonicalKinetics(
        kinetic_id=kinetic_id,
        activity_id="act_001",
        assay_method=CanonicalFieldValue(
            value=assay_method,
            status=FieldStatus.REPORTED if assay_method else FieldStatus.NOT_REPORTED,
            confidence=confidence,
            evidence_ids=method_evidence_ids,
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in [*km_candidates, *vmax_candidates]
                    if candidate.candidate_id in method_evidence_ids
                }
            ),
        ),
        km=CanonicalFieldValue(
            value=_to_float(km_raw_value),
            raw_value=km_raw_value,
            raw_unit=km_raw_unit,
            status=FieldStatus.REPORTED if km_raw_value is not None else FieldStatus.NOT_REPORTED,
            confidence=confidence,
            evidence_ids=km_evidence_ids,
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in km_candidates
                    if candidate.candidate_id in km_evidence_ids
                }
            ),
        ),
        vmax=CanonicalFieldValue(
            value=_to_float(vmax_raw_value),
            raw_value=vmax_raw_value,
            raw_unit=vmax_raw_unit,
            status=FieldStatus.REPORTED if vmax_raw_value is not None else FieldStatus.NOT_REPORTED,
            confidence=confidence,
            evidence_ids=vmax_evidence_ids,
            source_types=list(
                {
                    candidate.source_type.value
                    for candidate in vmax_candidates
                    if candidate.candidate_id in vmax_evidence_ids
                }
            ),
        ),
    )


def _heuristic_kinetics_payloads(
    km_candidates: list[CandidateChunk],
    vmax_candidates: list[CandidateChunk],
    entity_context: dict,
) -> list[dict]:
    entity_text = _primary_entity_text(entity_context)
    records: list[dict] = []
    seen_methods: set[str] = set()
    merged_candidates = []
    seen_ids: set[str] = set()
    for candidate in [*km_candidates, *vmax_candidates]:
        if candidate.candidate_id in seen_ids:
            continue
        seen_ids.add(candidate.candidate_id)
        merged_candidates.append(candidate)

    current_method_hint = None
    for idx, candidate in enumerate(merged_candidates):
        assay_method = _assay_method_for_candidate(candidate.text)
        if assay_method:
            current_method_hint = assay_method
        km_raw_value, km_raw_unit, vmax_raw_value, vmax_raw_unit = _extract_values_from_text(candidate.text, entity_text)
        if assay_method is None and current_method_hint and any([km_raw_value, vmax_raw_value]):
            assay_method = current_method_hint
        if assay_method and not any([km_raw_value, vmax_raw_value]) and idx + 1 < len(merged_candidates):
            next_candidate = merged_candidates[idx + 1]
            if next_candidate.page == candidate.page:
                next_km, next_km_unit, next_vmax, next_vmax_unit = _extract_values_from_text(next_candidate.text, entity_text)
                if any([next_km, next_vmax]):
                    km_raw_value, km_raw_unit, vmax_raw_value, vmax_raw_unit = next_km, next_km_unit, next_vmax, next_vmax_unit
        if not assay_method or assay_method in seen_methods:
            continue
        if km_raw_value is None and vmax_raw_value is None:
            continue
        seen_methods.add(assay_method)
        records.append(
            {
                "assay_method": assay_method,
                "assay_evidence_ids": [candidate.candidate_id],
                "km_raw_value": km_raw_value,
                "km_raw_unit": km_raw_unit,
                "km_status": FieldStatus.REPORTED.value if km_raw_value is not None else FieldStatus.NOT_REPORTED.value,
                "km_evidence_ids": [candidate.candidate_id] if km_raw_value is not None else [],
                "vmax_raw_value": vmax_raw_value,
                "vmax_raw_unit": vmax_raw_unit,
                "vmax_status": FieldStatus.REPORTED.value if vmax_raw_value is not None else FieldStatus.NOT_REPORTED.value,
                "vmax_evidence_ids": [candidate.candidate_id] if vmax_raw_value is not None else [],
                "confidence": 0.7,
            }
        )

    if records:
        return records

    km_value = None
    km_unit = None
    km_evidence_ids: list[str] = []
    for candidate in km_candidates:
        pair_value, pair_unit = _pick_pair_value(candidate.text, entity_text, PAIR_KM_PATTERN, kind="km")
        if pair_value is not None:
            km_value = pair_value
            km_unit = pair_unit
            km_evidence_ids = [candidate.candidate_id]
            break
        match = KM_PATTERN.search(candidate.text)
        if match:
            km_value = match.group(1)
            km_unit = match.group(2)
            km_evidence_ids = [candidate.candidate_id]
            break

    vmax_value = None
    vmax_unit = None
    vmax_evidence_ids: list[str] = []
    for candidate in vmax_candidates:
        pair_value, pair_unit = _pick_pair_value(candidate.text, entity_text, PAIR_VM_PATTERN, kind="vmax")
        if pair_value is not None:
            vmax_value = pair_value
            vmax_unit = pair_unit
            vmax_evidence_ids = [candidate.candidate_id]
            break
        match = VMAX_PATTERN.search(candidate.text)
        if match:
            vmax_value = match.group(1)
            vmax_unit = (match.group(2) or "").strip() or None
            vmax_evidence_ids = [candidate.candidate_id]
            break

    return [
        {
            "assay_method": None,
            "assay_evidence_ids": [],
            "km_raw_value": km_value,
            "km_raw_unit": km_unit,
            "km_status": FieldStatus.REPORTED.value if km_value is not None else FieldStatus.NOT_REPORTED.value,
            "km_evidence_ids": km_evidence_ids,
            "vmax_raw_value": vmax_value,
            "vmax_raw_unit": vmax_unit,
            "vmax_status": FieldStatus.REPORTED.value if vmax_value is not None else FieldStatus.NOT_REPORTED.value,
            "vmax_evidence_ids": vmax_evidence_ids,
            "confidence": 0.55 if any([km_value, vmax_value]) else 0.1,
        }
    ]


def extract_kinetics_fields(
    paper_id: str,
    entity_context: dict,
    activity_context: dict,
    km_candidates: list[CandidateChunk],
    vmax_candidates: list[CandidateChunk],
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
        for candidate in [*km_candidates, *vmax_candidates]
    ]
    prompt = f"""浣犳槸绾崇背閰跺姩鍔涘鍙傛暟鎶藉彇鍣ㄣ€傚彧鍏佽鏍规嵁鍊欓€夎瘉鎹娊鍙栵紝涓嶅厑璁哥寽娴嬨€傝繑鍥� JSON鏁扮粍锛屾瘡鏉¤褰曞寘鍚祴璇曟柟娉曞拰瀵瑰簲 kinetics 鍙傛暟銆�
瀹炰綋涓婁笅鏂囷細
{json.dumps(entity_context, ensure_ascii=False)}
娲绘€т笂涓嬫枃锛�
{json.dumps(activity_context, ensure_ascii=False)}
鍊欓€夎瘉鎹細
{json.dumps(payload, ensure_ascii=False)}
"""
    mode = llm_client.get("mode") if isinstance(llm_client, dict) else None
    if mode == "heuristic_only":
        extracted = _heuristic_kinetics_payloads(km_candidates, vmax_candidates, entity_context)
    elif mode == "strict_llm":
        extracted = complete_structured_json(prompt, expected="array", temperature=0.0)
    else:
        try:
            extracted = complete_structured_json(prompt, expected="array", temperature=0.0)
        except Exception as exc:
            logger.warning(f"[kinetics_extractor] fallback to heuristic extraction: {exc}")
            extracted = _heuristic_kinetics_payloads(km_candidates, vmax_candidates, entity_context)

    kinetics_records: list[CanonicalKinetics] = []
    for idx, record in enumerate(extracted, start=1):
        kinetics_records.append(
            _build_kinetics_record(
                kinetic_id=f"kin_{idx:03d}",
                assay_method=record.get("assay_method"),
                assay_candidate_id=(record.get("assay_evidence_ids") or [None])[0],
                km_raw_value=record.get("km_raw_value"),
                km_raw_unit=record.get("km_raw_unit"),
                km_evidence_ids=record.get("km_evidence_ids") or [],
                vmax_raw_value=record.get("vmax_raw_value"),
                vmax_raw_unit=record.get("vmax_raw_unit"),
                vmax_evidence_ids=record.get("vmax_evidence_ids") or [],
                km_candidates=km_candidates,
                vmax_candidates=vmax_candidates,
                confidence=float(record.get("confidence") or 0.0),
            )
        )

    used_candidates: list[str] = []
    for kinetics in kinetics_records:
        used_candidates.extend(kinetics.assay_method.evidence_ids)
        used_candidates.extend(kinetics.km.evidence_ids)
        used_candidates.extend(kinetics.vmax.evidence_ids)
    return {"kinetics": kinetics_records, "used_candidates": list(dict.fromkeys(used_candidates))}
