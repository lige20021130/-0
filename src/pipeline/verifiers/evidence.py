from __future__ import annotations

from src.models.canonical import CanonicalFieldValue, EvidenceObject, FieldStatus, VerificationResult


def _normalize_text(value: str) -> str:
    normalized = value.lower().replace("μ", "u").replace("×", "x")
    normalized = normalized.replace("−", "-")
    normalized = normalized.replace("^", "")
    normalized = " ".join(normalized.split())
    normalized = normalized.replace(" -", "-").replace("- ", "-")
    return normalized


def verify_evidence_support(
    field_name: str,
    value_obj: CanonicalFieldValue,
    evidences: list[EvidenceObject],
    *,
    target_type: str | None = None,
    target_id: str | None = None,
) -> VerificationResult:
    issues: list[str] = []
    assigned_status = value_obj.status
    result = "pass"
    if not evidences:
        assigned_status = FieldStatus.NOT_REPORTED
        issues.append("missing_evidence")
        result = "fail"
    elif field_name == "role" and str(value_obj.value or "").lower() == "primary":
        assigned_status = FieldStatus.REPORTED
        result = "pass"
    elif value_obj.value is None and value_obj.status == FieldStatus.REPORTED:
        assigned_status = FieldStatus.AMBIGUOUS
        issues.append("reported_without_value")
        result = "review"
    else:
        value_tokens = []
        if value_obj.value is not None:
            value_tokens.append(str(value_obj.value).lower())
        if value_obj.raw_value not in (None, ""):
            value_tokens.append(str(value_obj.raw_value).lower())
        if value_obj.raw_unit:
            value_tokens.extend([token + " " + value_obj.raw_unit.lower() for token in list(value_tokens)])
        normalized_tokens = [_normalize_text(token) for token in value_tokens if token]
        normalized_evidences = [_normalize_text(evidence.snippet) for evidence in evidences]
        if normalized_tokens and not any(
            token and token in evidence_text
            for evidence_text in normalized_evidences
            for token in normalized_tokens
        ):
            assigned_status = FieldStatus.AMBIGUOUS
            issues.append("value_not_explicit_in_evidence")
            result = "review"
    return VerificationResult(
        verification_id=f"verify-evidence-{field_name}",
        target_type=target_type or ("entity" if field_name in {"nanozyme_type", "role"} else "activity"),
        target_id=target_id or ("ent_001" if field_name in {"nanozyme_type", "role"} else "act_001"),
        field_name=field_name,
        verifier_name="evidence_support_verifier",
        result=result,
        assigned_status=assigned_status,
        issues=issues,
        review_required=result == "review",
    )
