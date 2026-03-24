import unittest
from unittest.mock import patch

from src.models.canonical import CandidateChunk, CandidateSourceType
from src.pipeline.extractors.activity import extract_activity_fields


class ActivityExtractorTest(unittest.TestCase):
    @patch("src.pipeline.extractors.activity.complete_structured_json")
    def test_extract_activity_fields_from_candidates_only(self, mock_complete) -> None:
        mock_complete.return_value = {
            "enzyme_mimicking": "POD",
            "enzyme_mimicking_status": "reported",
            "enzyme_mimicking_evidence_ids": ["a1"],
            "substrate": "TMB",
            "substrate_status": "reported",
            "substrate_evidence_ids": ["s1"],
            "application_field": None,
            "application_field_status": "not_reported",
            "application_field_evidence_ids": [],
            "confidence": 0.8,
        }
        result = extract_activity_fields(
            "paper",
            {"entity_id": "ent_001"},
            [CandidateChunk(candidate_id="a1", source_type=CandidateSourceType.TEXT, text="peroxidase-like activity")],
            [CandidateChunk(candidate_id="s1", source_type=CandidateSourceType.TEXT, text="TMB was used as substrate")],
            None,
        )
        self.assertEqual(result["activities"][0].enzyme_mimicking.value, "POD")

    @patch("src.pipeline.extractors.activity.complete_structured_json")
    def test_extract_substrate_with_evidence(self, mock_complete) -> None:
        mock_complete.return_value = {
            "enzyme_mimicking": "POD",
            "enzyme_mimicking_status": "reported",
            "enzyme_mimicking_evidence_ids": ["a1"],
            "substrate": "H2O2",
            "substrate_status": "reported",
            "substrate_evidence_ids": ["s1"],
            "application_field": None,
            "application_field_status": "not_reported",
            "application_field_evidence_ids": [],
            "confidence": 0.8,
        }
        result = extract_activity_fields(
            "paper",
            {"entity_id": "ent_001"},
            [CandidateChunk(candidate_id="a1", source_type=CandidateSourceType.TEXT, text="peroxidase-like activity")],
            [CandidateChunk(candidate_id="s1", source_type=CandidateSourceType.TEXT, text="H2O2 substrate")],
            None,
        )
        self.assertEqual(result["activities"][0].substrate.evidence_ids, ["s1"])

    @patch("src.pipeline.extractors.activity.complete_structured_json")
    def test_application_field_optional(self, mock_complete) -> None:
        mock_complete.return_value = {
            "enzyme_mimicking": "POD",
            "enzyme_mimicking_status": "reported",
            "enzyme_mimicking_evidence_ids": ["a1"],
            "substrate": "TMB",
            "substrate_status": "reported",
            "substrate_evidence_ids": ["s1"],
            "application_field": None,
            "application_field_status": "not_reported",
            "application_field_evidence_ids": [],
            "confidence": 0.8,
        }
        result = extract_activity_fields("paper", {}, [], [], None)
        self.assertIsNotNone(result["activities"][0].application_field)


if __name__ == "__main__":
    unittest.main()
