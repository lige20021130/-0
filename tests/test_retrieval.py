import unittest

from src.models.canonical import CandidateSourceType
from src.parsers.parser_adapter import ParsedBlock, ParsedDocument, ParsedFigure
from src.pipeline.retrieval import build_candidate_index, build_field_queries, retrieve_field_candidates


class RetrievalTest(unittest.TestCase):
    def test_build_candidate_index_from_blocks_tables_captions(self) -> None:
        doc = ParsedDocument(
            pdf_path="paper.pdf",
            pdf_hash="abc",
            parser_used="pymupdf",
            total_pages=1,
            total_blocks=2,
            total_tables=1,
            total_figures=1,
            blocks=[
                ParsedBlock(block_id="b1", page=0, block_type="paragraph", content="Fe3O4 nanozyme was prepared."),
                ParsedBlock(block_id="t1", page=0, block_type="table", content="Km 0.25 mM", table_html="<table><tr><td>Km</td><td>0.25 mM</td></tr></table>"),
            ],
            figures=[ParsedFigure(figure_id="f1", page=0, image_path="f1.png", caption="Figure 1. Vmax = 12 uM/s", parser="pymupdf")],
        )
        index = build_candidate_index("paper", doc, "pymupdf")
        self.assertEqual(len(index.chunks), 4)
        self.assertIn(CandidateSourceType.TABLE, {item.source_type for item in index.chunks})
        self.assertIn(CandidateSourceType.CAPTION, {item.source_type for item in index.chunks})

    def test_reference_blocks_filtered(self) -> None:
        doc = ParsedDocument(
            pdf_path="paper.pdf",
            pdf_hash="abc",
            parser_used="pymupdf",
            total_pages=1,
            total_blocks=2,
            total_tables=0,
            total_figures=0,
            blocks=[
                ParsedBlock(block_id="b1", page=0, block_type="paragraph", content="The Km value was 0.25 mM."),
                ParsedBlock(block_id="b2", page=0, block_type="paragraph", content="[12] Smith et al. doi:10.1/example", metadata={"section": "references"}),
            ],
        )
        index = build_candidate_index("paper", doc, "pymupdf")
        km_candidates = retrieve_field_candidates(index, build_field_queries()["km"])
        self.assertEqual(len(km_candidates), 1)
        self.assertEqual(km_candidates[0].block_id, "b1")

    def test_km_query_ranks_kinetics_blocks_higher(self) -> None:
        doc = ParsedDocument(
            pdf_path="paper.pdf",
            pdf_hash="abc",
            parser_used="pymupdf",
            total_pages=1,
            total_blocks=2,
            total_tables=0,
            total_figures=0,
            blocks=[
                ParsedBlock(block_id="b1", page=0, block_type="paragraph", content="The Michaelis-Menten plot showed Km = 0.2 mM."),
                ParsedBlock(block_id="b2", page=0, block_type="paragraph", content="The material was used for biosensor design."),
            ],
        )
        index = build_candidate_index("paper", doc, "pymupdf")
        km_candidates = retrieve_field_candidates(index, build_field_queries()["km"])
        self.assertEqual(km_candidates[0].block_id, "b1")


if __name__ == "__main__":
    unittest.main()
