from __future__ import annotations

from src.models.canonical import CanonicalFieldValue, FieldStatus, VerificationResult


def normalize_km_to_mM(raw_value, raw_unit):
    if raw_value in (None, ""):
        return None
    unit = (raw_unit or "").strip().lower().replace("μ", "u")
    value = float(raw_value)
    if unit == "mm":
        return value
    if unit == "um":
        return value / 1000.0
    return None


def verify_unit_sanity(field_name: str, value_obj: CanonicalFieldValue, *, target_id: str = "kin_001") -> VerificationResult:
    issues: list[str] = []
    assigned_status = value_obj.status
    result = "pass"
    if value_obj.value is None:
        assigned_status = FieldStatus.NOT_REPORTED
        result = "fail"
        issues.append("missing_value")
    elif field_name == "km":
        normalized = normalize_km_to_mM(value_obj.raw_value, value_obj.raw_unit)
        if normalized is None:
            assigned_status = FieldStatus.AMBIGUOUS
            result = "review"
            issues.append("unrecognized_km_unit")
        else:
            value_obj.canonical_unit = "mM"
            value_obj.value = normalized
    elif field_name == "vmax":
        if not value_obj.raw_unit:
            assigned_status = FieldStatus.AMBIGUOUS
            result = "review"
            issues.append("missing_vmax_unit")
    return VerificationResult(
        verification_id=f"verify-unit-{target_id}-{field_name}",
        target_type="kinetics",
        target_id=target_id,
        field_name=field_name,
        verifier_name="unit_sanity_verifier",
        result=result,
        assigned_status=assigned_status,
        issues=issues,
        review_required=result == "review",
    )
