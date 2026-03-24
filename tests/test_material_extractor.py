import unittest
from unittest.mock import patch

from src.models.canonical import CandidateChunk, CandidateSourceType, FieldStatus
from src.pipeline.extractors.material import extract_material_fields


class MaterialExtractorTest(unittest.TestCase):
    @patch("src.pipeline.extractors.material.complete_structured_json")
    def test_extract_material_fields_returns_evidence_ids(self, mock_complete) -> None:
        mock_complete.return_value = {
            "nanozyme_type": "Fe3O4",
            "nanozyme_type_status": "reported",
            "nanozyme_type_evidence_ids": ["c1"],
            "role": "primary",
            "role_status": "reported",
            "role_evidence_ids": ["c2"],
            "confidence": 0.91,
        }
        result = extract_material_fields(
            "paper",
            [CandidateChunk(candidate_id="c1", source_type=CandidateSourceType.TEXT, text="Fe3O4 nanozyme")],
            [CandidateChunk(candidate_id="c2", source_type=CandidateSourceType.TEXT, text="The prepared nanozyme")],
        )
        entity = result["entities"][0]
        self.assertEqual(entity.nanozyme_type.evidence_ids, ["c1"])
        self.assertEqual(entity.role.evidence_ids, ["c2"])

    @patch("src.pipeline.extractors.material.complete_structured_json")
    def test_role_primary_control_reference_minimal(self, mock_complete) -> None:
        mock_complete.return_value = {
            "nanozyme_type": "Fe3O4",
            "nanozyme_type_status": "reported",
            "nanozyme_type_evidence_ids": ["c1"],
            "role": "reference",
            "role_status": "reported",
            "role_evidence_ids": ["c2"],
            "confidence": 0.7,
        }
        result = extract_material_fields(
            "paper",
            [CandidateChunk(candidate_id="c1", source_type=CandidateSourceType.TEXT, text="Fe3O4 nanozyme")],
            [CandidateChunk(candidate_id="c2", source_type=CandidateSourceType.TEXT, text="HRP was used as reference enzyme")],
        )
        self.assertEqual(result["entities"][0].role.value, "reference")

    @patch("src.pipeline.extractors.material.complete_structured_json")
    def test_missing_material_sets_not_reported_or_ambiguous(self, mock_complete) -> None:
        mock_complete.return_value = {
            "nanozyme_type": None,
            "nanozyme_type_status": "not_reported",
            "nanozyme_type_evidence_ids": [],
            "role": "primary",
            "role_status": "reported",
            "role_evidence_ids": [],
            "confidence": 0.2,
        }
        result = extract_material_fields("paper", [], [])
        self.assertEqual(result["entities"][0].nanozyme_type.status, FieldStatus.NOT_REPORTED)


if __name__ == "__main__":
    unittest.main()
