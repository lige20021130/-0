from __future__ import annotations

from src.models.canonical import CanonicalFieldValue, EvidenceObject, FieldStatus, VerificationResult


def verify_kinetics(
    target_id: str,
    km_value: CanonicalFieldValue,
    vmax_value: CanonicalFieldValue,
    evidences: list[EvidenceObject],
    activity_context: dict,
) -> list[VerificationResult]:
    outputs: list[VerificationResult] = []
    for field_name, value_obj in (("km", km_value), ("vmax", vmax_value)):
        issues: list[str] = []
        status = value_obj.status
        result = "pass"
        if value_obj.value is None:
            status = FieldStatus.NOT_REPORTED
            result = "fail"
            issues.append("missing_value")
        elif not value_obj.raw_unit:
            status = FieldStatus.AMBIGUOUS
            result = "review"
            issues.append("missing_unit")
        if field_name == "km" and not activity_context.get("substrate"):
            status = FieldStatus.AMBIGUOUS
            result = "review"
            issues.append("missing_substrate_binding")
        outputs.append(
            VerificationResult(
                verification_id=f"verify-kinetics-{target_id}-{field_name}",
                target_type="kinetics",
                target_id=target_id,
                field_name=field_name,
                verifier_name="kinetics_verifier",
                result=result,
                assigned_status=status,
                issues=issues,
                review_required=result == "review",
            )
        )
    return outputs
