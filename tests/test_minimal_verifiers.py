import unittest

from src.models.canonical import CanonicalFieldValue, CandidateSourceType, EvidenceObject, FieldStatus
from src.pipeline.verifiers.activity import verify_activity
from src.pipeline.verifiers.evidence import verify_evidence_support
from src.pipeline.verifiers.units import verify_unit_sanity


class MinimalVerifierTest(unittest.TestCase):
    def test_km_without_unit_becomes_ambiguous(self) -> None:
        result = verify_unit_sanity("km", CanonicalFieldValue(value=0.25, raw_value=0.25, raw_unit=None))
        self.assertEqual(result.assigned_status, FieldStatus.AMBIGUOUS)

    def test_conflicting_activity_types_becomes_conflicted_or_review(self) -> None:
        results = verify_activity(
            CanonicalFieldValue(value="POD", status=FieldStatus.REPORTED),
            CanonicalFieldValue(value="TMB", status=FieldStatus.REPORTED),
            [EvidenceObject(evidence_id="e1", source_type=CandidateSourceType.TEXT, snippet="catalase-like activity with TMB")],
            {},
        )
        self.assertTrue(any(item.assigned_status in {FieldStatus.AMBIGUOUS, FieldStatus.CONFLICTED} for item in results))

    def test_unsupported_evidence_returns_fail_or_review(self) -> None:
        result = verify_evidence_support(
            "substrate",
            CanonicalFieldValue(value="TMB", status=FieldStatus.REPORTED),
            [EvidenceObject(evidence_id="e1", source_type=CandidateSourceType.TEXT, snippet="The material was synthesized by hydrothermal method.")],
        )
        self.assertIn(result.result, {"fail", "review"})


if __name__ == "__main__":
    unittest.main()
