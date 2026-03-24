import unittest
from unittest.mock import patch

from src.agents.text_mining_agent import run_text_mining


class TextMiningCompatTest(unittest.TestCase):
    @patch("src.agents.text_mining_agent.complete_structured_json")
    def test_run_text_mining_uses_direct_structured_extraction(self, mock_complete_structured_json) -> None:
        mock_complete_structured_json.side_effect = [
            {
                "nanozyme_type": "Fe3O4",
                "composition": "Fe3O4",
                "size_nm": 12.0,
                "morphology": "sphere",
            },
            {
                "method": "hydrothermal",
                "precursors": ["FeCl3"],
                "temperature_celsius": 180,
            },
            [
                {
                    "substrate": "TMB",
                    "km_mM": 0.25,
                    "vmax_uM_s": 12.0,
                    "enzyme_mimicking": "POD",
                }
            ],
            {
                "application_field": "biosensor",
                "detection_target": "H2O2",
                "lod_nM": 5.0,
            },
        ]

        result = run_text_mining(
            sections={"results": "Fe3O4 nanozyme with Km 0.25 mM for TMB in biosensor."},
            abstract="A nanozyme paper.",
        )

        self.assertEqual(result["nanozyme"]["nanozyme_type"], "Fe3O4")
        self.assertEqual(result["synthesis"]["method"], "hydrothermal")
        self.assertEqual(len(result["kinetics"]), 1)
        self.assertEqual(result["application"]["application_field"], "biosensor")
        self.assertEqual(result["extraction_confidence"], 0.9)


if __name__ == "__main__":
    unittest.main()
