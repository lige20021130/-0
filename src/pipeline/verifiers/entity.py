from __future__ import annotations

from src.models.canonical import CanonicalFieldValue, EvidenceObject, FieldStatus, VerificationResult


def verify_entity(nanozyme_value: CanonicalFieldValue, role_value: CanonicalFieldValue, evidences: list[EvidenceObject]) -> list[VerificationResult]:
    joined = " ".join(evidence.snippet.lower() for evidence in evidences)
    results: list[VerificationResult] = []
    nanozyme_status = nanozyme_value.status
    nanozyme_issues: list[str] = []
    if nanozyme_value.value and str(nanozyme_value.value).lower() not in joined:
        nanozyme_status = FieldStatus.AMBIGUOUS
        nanozyme_issues.append("nanozyme_value_not_explicit")
    if nanozyme_value.value is None:
        nanozyme_status = FieldStatus.NOT_REPORTED
        nanozyme_issues.append("missing_nanozyme")
    results.append(
        VerificationResult(
            verification_id="verify-entity-nanozyme_type",
            target_type="entity",
            target_id="ent_001",
            field_name="nanozyme_type",
            verifier_name="entity_verifier",
            result="pass" if not nanozyme_issues else "review",
            assigned_status=nanozyme_status,
            issues=nanozyme_issues,
            review_required=bool(nanozyme_issues),
        )
    )

    role_status = role_value.status
    role_issues: list[str] = []
    if role_value.value and role_value.value not in {"primary", "control", "reference"}:
        role_status = FieldStatus.AMBIGUOUS
        role_issues.append("invalid_role_value")
    if role_value.value == "reference" and "hrp" not in joined and "reference enzyme" not in joined:
        role_status = FieldStatus.AMBIGUOUS
        role_issues.append("reference_role_not_supported")
    results.append(
        VerificationResult(
            verification_id="verify-entity-role",
            target_type="entity",
            target_id="ent_001",
            field_name="role",
            verifier_name="entity_verifier",
            result="pass" if not role_issues else "review",
            assigned_status=role_status,
            issues=role_issues,
            review_required=bool(role_issues),
        )
    )
    return results
