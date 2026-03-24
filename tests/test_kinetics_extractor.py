import unittest
from unittest.mock import patch

from src.models.canonical import CandidateChunk, CandidateSourceType, FieldStatus
from src.pipeline.extractors.kinetics import extract_kinetics_fields


class KineticsExtractorTest(unittest.TestCase):
    @patch("src.pipeline.extractors.kinetics.complete_structured_json")
    def test_extract_km_and_vmax_with_raw_unit(self, mock_complete) -> None:
        mock_complete.return_value = {
            "km_raw_value": "0.25",
            "km_raw_unit": "mM",
            "km_status": "reported",
            "km_evidence_ids": ["k1"],
            "vmax_raw_value": "12.0",
            "vmax_raw_unit": "uM/s",
            "vmax_status": "reported",
            "vmax_evidence_ids": ["v1"],
            "confidence": 0.9,
        }
        result = extract_kinetics_fields(
            "paper",
            {},
            {},
            [CandidateChunk(candidate_id="k1", source_type=CandidateSourceType.TEXT, text="Km = 0.25 mM")],
            [CandidateChunk(candidate_id="v1", source_type=CandidateSourceType.TEXT, text="Vmax = 12.0 uM/s")],
        )
        kinetics = result["kinetics"][0]
        self.assertEqual(kinetics.km.raw_unit, "mM")
        self.assertEqual(kinetics.vmax.raw_unit, "uM/s")

    @patch("src.pipeline.extractors.kinetics.complete_structured_json")
    def test_extractor_does_not_use_full_text(self, mock_complete) -> None:
        mock_complete.return_value = {
            "km_raw_value": None,
            "km_raw_unit": None,
            "km_status": "not_reported",
            "km_evidence_ids": [],
            "vmax_raw_value": None,
            "vmax_raw_unit": None,
            "vmax_status": "not_reported",
            "vmax_evidence_ids": [],
            "confidence": 0.2,
        }
        result = extract_kinetics_fields("paper", {}, {}, [], [])
        self.assertEqual(result["kinetics"][0].km.status, FieldStatus.NOT_REPORTED)

    @patch("src.pipeline.extractors.kinetics.complete_structured_json")
    def test_missing_value_returns_not_reported(self, mock_complete) -> None:
        mock_complete.return_value = {
            "km_raw_value": None,
            "km_raw_unit": None,
            "km_status": "not_reported",
            "km_evidence_ids": [],
            "vmax_raw_value": None,
            "vmax_raw_unit": None,
            "vmax_status": "not_reported",
            "vmax_evidence_ids": [],
            "confidence": 0.0,
        }
        kinetics = extract_kinetics_fields("paper", {}, {}, [], [])["kinetics"][0]
        self.assertEqual(kinetics.km.status, FieldStatus.NOT_REPORTED)


if __name__ == "__main__":
    unittest.main()
