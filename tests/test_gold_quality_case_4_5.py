import unittest

from src.models.canonical import CandidateChunk, CandidateSourceType
from src.pipeline.extractors.activity import extract_activity_fields
from src.pipeline.extractors.kinetics import extract_kinetics_fields
from src.pipeline.extractors.material import extract_material_fields


class GoldQualityCase45Test(unittest.TestCase):
    def test_material_activity_kinetics_heuristics_match_gold_case(self) -> None:
        material_candidates = [
            CandidateChunk(
                candidate_id="m1",
                source_type=CandidateSourceType.TEXT,
                text=(
                    "In this study, we synthesized defect rich MnCo2O4 nanotubes by introducing oxygen vacancies "
                    "(defined as RMnCo2O4 nanotubes) to serve as efficient SERS substrates with a favorable oxidase-like property."
                ),
            )
        ]
        role_candidates = material_candidates
        material_result = extract_material_fields(
            "paper-4-5",
            material_candidates,
            role_candidates,
            llm_client={"mode": "heuristic_only"},
        )
        entity = material_result["entities"][0]
        self.assertEqual(entity.nanozyme_type.value, "R-MnCo2O4 nanotubes")
        self.assertEqual(entity.role.value, "primary")

        activity_candidates = [
            CandidateChunk(
                candidate_id="a1",
                source_type=CandidateSourceType.TEXT,
                text="The R-MnCo2O4 nanotubes showed a favorable oxidase-like activity toward oxidation with the aid of molecular oxygen.",
            )
        ]
        substrate_candidates = [
            CandidateChunk(
                candidate_id="s1",
                source_type=CandidateSourceType.TEXT,
                text="We further studied the steady state kinetics of the R-MnCo2O4 nanotubes catalyzed TMB oxidation.",
            )
        ]
        app_candidates = [
            CandidateChunk(
                candidate_id="app1",
                source_type=CandidateSourceType.TEXT,
                text="This work demonstrated the improved SERS sensitivity of defective semiconductors for the application of enzyme mimicking, providing a new frontier to construct highly sensitive biosensors.",
            )
        ]
        activity_result = extract_activity_fields(
            "paper-4-5",
            entity.model_dump(),
            activity_candidates,
            substrate_candidates,
            app_candidates,
            llm_client={"mode": "heuristic_only"},
        )
        activity = activity_result["activities"][0]
        self.assertEqual(activity.enzyme_mimicking.value, "oxidase-like")
        self.assertEqual(activity.substrate.value, "TMB")
        self.assertEqual(activity.application_field.value, "biosensor")

        kinetics_candidates = [
            CandidateChunk(
                candidate_id="k0",
                source_type=CandidateSourceType.TEXT,
                text=(
                    "By UV-vis absorption measurement, as shown in Figure 6a,b, the resulting V m values of the MnCo2O4 and R-MnCo2O4 nanotubes are "
                    "33 × 10 -8 and 14 × 10 -8 M s -1, respectively. At the same time, the K m values of the MnCo2O4 "
                    "and R-MnCo2O4 nanotubes are 0.33 and 0.14 mM, respectively."
                ),
            ),
            CandidateChunk(
                candidate_id="k1",
                source_type=CandidateSourceType.TEXT,
                text=(
                    "As shown in Figure 6c,d, the resulting V m values of the MnCo2O4 and R-MnCo2O4 nanotubes are calculated "
                    "to be 17 × 10 -8 and 12 × 10 -8 M s -1, and the K m values of the MnCo2O4 and R-MnCo2O4 nanotubes are "
                    "0.05 and 0.018 mM, respectively. The results demonstrate that the V m values measured by the "
                    "SERS-kinetics method are close to that obtained by the UV-vis approach."
                ),
            )
        ]
        kinetics_result = extract_kinetics_fields(
            "paper-4-5",
            entity.model_dump(),
            activity.model_dump(),
            kinetics_candidates,
            kinetics_candidates,
            llm_client={"mode": "heuristic_only"},
        )
        self.assertEqual(len(kinetics_result["kinetics"]), 2)
        kinetics_by_method = {item.assay_method.value: item for item in kinetics_result["kinetics"]}
        self.assertIn("UV-vis", kinetics_by_method)
        self.assertIn("SERS-kinetics", kinetics_by_method)
        self.assertAlmostEqual(float(kinetics_by_method["UV-vis"].km.value), 0.14, places=6)
        self.assertAlmostEqual(float(kinetics_by_method["SERS-kinetics"].km.value), 0.018, places=6)
        self.assertAlmostEqual(float(kinetics_by_method["UV-vis"].vmax.value), 1.4e-7, places=12)
        self.assertAlmostEqual(float(kinetics_by_method["SERS-kinetics"].vmax.value), 1.2e-7, places=12)
        self.assertEqual(kinetics_by_method["SERS-kinetics"].vmax.raw_value, "12 x 10^-8")


if __name__ == "__main__":
    unittest.main()
