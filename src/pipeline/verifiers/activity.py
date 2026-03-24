from __future__ import annotations

from src.models.canonical import CanonicalFieldValue, EvidenceObject, FieldStatus, VerificationResult


def verify_activity(
    enzyme_value: CanonicalFieldValue,
    substrate_value: CanonicalFieldValue,
    evidences: list[EvidenceObject],
    entity_context: dict,
) -> list[VerificationResult]:
    joined = " ".join(evidence.snippet.lower() for evidence in evidences)
    outputs: list[VerificationResult] = []

    enzyme_status = enzyme_value.status
    enzyme_issues: list[str] = []
    if enzyme_value.value and str(enzyme_value.value).lower() not in joined:
        enzyme_status = FieldStatus.AMBIGUOUS
        enzyme_issues.append("activity_not_explicit")
    if enzyme_value.value is None:
        enzyme_status = FieldStatus.NOT_REPORTED
        enzyme_issues.append("missing_activity")
    outputs.append(
        VerificationResult(
            verification_id="verify-activity-enzyme_mimicking",
            target_type="activity",
            target_id="act_001",
            field_name="enzyme_mimicking",
            verifier_name="activity_verifier",
            result="pass" if not enzyme_issues else "review",
            assigned_status=enzyme_status,
            issues=enzyme_issues,
            review_required=bool(enzyme_issues),
        )
    )

    substrate_status = substrate_value.status
    substrate_issues: list[str] = []
    if substrate_value.value is None:
        substrate_status = FieldStatus.NOT_REPORTED
        substrate_issues.append("missing_substrate")
    elif str(substrate_value.value).lower() not in joined:
        substrate_status = FieldStatus.AMBIGUOUS
        substrate_issues.append("substrate_not_explicit")
    outputs.append(
        VerificationResult(
            verification_id="verify-activity-substrate",
            target_type="activity",
            target_id="act_001",
            field_name="substrate",
            verifier_name="activity_verifier",
            result="pass" if not substrate_issues else "review",
            assigned_status=substrate_status,
            issues=substrate_issues,
            review_required=bool(substrate_issues),
        )
    )
    return outputs
