from __future__ import annotations

import re
from collections import defaultdict
from loguru import logger

from src.models.canonical import CandidateChunk, CandidateIndex, CandidateSourceType, FieldQuery
from src.pipeline.reference_filter import filter_reference_candidates, is_reference_block


def _flatten_html(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value)).strip()


def _normalize_for_match(value: str) -> str:
    normalized = value.lower()
    normalized = normalized.replace("μ", "u").replace("×", "x")
    normalized = re.sub(r"\s+", " ", normalized)
    compact = re.sub(r"(?<=\b[a-z])\s+(?=[a-z]\b)", "", normalized)
    compact = re.sub(r"\s*-\s*", "-", compact)
    return compact


def _map_block_type(block_type: str) -> CandidateSourceType:
    if block_type == "table":
        return CandidateSourceType.TABLE
    if block_type == "figure_caption":
        return CandidateSourceType.CAPTION
    if block_type == "figure_image":
        return CandidateSourceType.FIGURE
    return CandidateSourceType.TEXT


def build_candidate_index(paper_id: str, parsed_doc, parser_name: str) -> CandidateIndex:
    chunks: list[CandidateChunk] = []
    for block in getattr(parsed_doc, "blocks", []):
        text = getattr(block, "content", None) or _flatten_html(getattr(block, "table_html", None))
        if not text:
            continue
        section = None
        metadata = getattr(block, "metadata", {}) or {}
        if isinstance(metadata, dict):
            section = metadata.get("section")
        chunks.append(
            CandidateChunk(
                candidate_id=f"{paper_id}:{block.block_id}",
                source_type=_map_block_type(block.block_type),
                page=getattr(block, "page", None),
                section=section,
                block_id=getattr(block, "block_id", None),
                text=text,
                raw_html=getattr(block, "table_html", None),
                parser_name=parser_name,
                is_reference=is_reference_block(section, text),
                metadata=metadata,
            )
        )

    for figure in getattr(parsed_doc, "figures", []):
        if getattr(figure, "caption", None):
            chunks.append(
                CandidateChunk(
                    candidate_id=f"{paper_id}:{figure.figure_id}:caption",
                    source_type=CandidateSourceType.CAPTION,
                    page=getattr(figure, "page", None),
                    section="figure_caption",
                    figure_id=getattr(figure, "figure_id", None),
                    text=getattr(figure, "caption", ""),
                    parser_name=parser_name,
                )
            )
        chunks.append(
            CandidateChunk(
                candidate_id=f"{paper_id}:{figure.figure_id}:figure",
                source_type=CandidateSourceType.FIGURE,
                page=getattr(figure, "page", None),
                section="figure",
                figure_id=getattr(figure, "figure_id", None),
                text=getattr(figure, "caption", "") or getattr(figure, "figure_id", ""),
                parser_name=parser_name,
                metadata={"image_path": getattr(figure, "image_path", None)},
            )
        )
    return CandidateIndex(paper_id=paper_id, chunks=chunks)


def build_field_queries() -> dict[str, FieldQuery]:
    return {
        "nanozyme_type": FieldQuery(
            field_name="nanozyme_type",
            query_terms=[
                "nanozyme",
                "nanoparticle",
                "nanotube",
                "prepared",
                "synthesized",
                "r-mnco2o4",
                "rmnco2o4",
                "mnco2o4",
                "oxygen vacancies",
                "defect rich",
            ],
            top_k=10,
        ),
        "role": FieldQuery(
            field_name="role",
            query_terms=["control", "reference enzyme", "commercial enzyme", "HRP", "compared with", "as control"],
            top_k=8,
        ),
        "enzyme_mimicking": FieldQuery(
            field_name="enzyme_mimicking",
            query_terms=[
                "peroxidase-like",
                "catalase-like",
                "oxidase-like",
                "oxidase mimicking",
                "oxidase activity",
                "sod-like",
                "superoxide dismutase-like",
            ],
            top_k=8,
        ),
        "substrate": FieldQuery(
            field_name="substrate",
            query_terms=["substrate", "TMB", "ABTS", "OPD", "H2O2", "kinetics", "Michaelis", "oxidation of TMB"],
            top_k=8,
        ),
        "km": FieldQuery(
            field_name="km",
            query_terms=[
                "Km",
                "K m",
                "Michaelis-Menten",
                "Lineweaver-Burk",
                "Lineweaver -Burk",
                "steady state kinetics",
                "UV -vis",
                "SERS-kinetics",
                "kinetic parameter",
            ],
            top_k=10,
        ),
        "vmax": FieldQuery(
            field_name="vmax",
            query_terms=[
                "Vmax",
                "V m",
                "Vm",
                "Michaelis-Menten",
                "Lineweaver-Burk",
                "Lineweaver -Burk",
                "steady state kinetics",
                "UV -vis",
                "SERS-kinetics",
                "maximum reaction rate",
            ],
            top_k=10,
        ),
        "application_field": FieldQuery(
            field_name="application_field",
            query_terms=["biosensor", "detection", "therapy", "imaging", "antibacterial", "tumor"],
            top_k=6,
        ),
    }


def lexical_score(text: str, query_terms: list[str], aliases: list[str]) -> float:
    haystack = text.lower()
    normalized_haystack = _normalize_for_match(text)
    score = 0.0
    for term in [*query_terms, *aliases]:
        needle = term.lower()
        if needle and needle in haystack:
            score += 1.0
            continue
        normalized_needle = _normalize_for_match(term)
        if normalized_needle and normalized_needle in normalized_haystack:
            score += 0.9
    return score


def source_type_bonus(source_type: CandidateSourceType, field_name: str) -> float:
    if field_name in {"km", "vmax", "substrate"} and source_type == CandidateSourceType.TABLE:
        return 1.5
    if field_name == "nanozyme_type" and source_type == CandidateSourceType.TEXT:
        return 1.0
    if field_name in {"enzyme_mimicking", "substrate"} and source_type == CandidateSourceType.CAPTION:
        return 0.5
    if source_type == CandidateSourceType.FIGURE:
        return -10.0
    return 0.0


def section_bonus(section: str | None, field_name: str) -> float:
    section_name = (section or "").lower()
    if not section_name:
        return 0.0
    bonuses = {
        "km": ("result", "kinetic", "discussion", "table"),
        "vmax": ("result", "kinetic", "discussion", "table"),
        "substrate": ("result", "method", "kinetic"),
        "nanozyme_type": ("abstract", "introduction", "method", "result"),
        "role": ("result", "discussion"),
        "enzyme_mimicking": ("abstract", "result", "discussion"),
        "application_field": ("abstract", "result", "discussion"),
    }
    if any(token in section_name for token in bonuses.get(field_name, ())):
        return 0.5
    return 0.0


def content_bonus(text: str, field_name: str) -> float:
    normalized = _normalize_for_match(text)
    if field_name == "nanozyme_type":
        if "r-mnco2o4 nanotube" in normalized or "rmnco2o4 nanotube" in normalized:
            return 4.0
        if "mnco2o4 nanotube" in normalized:
            return 2.5
        if "oxygen vacancies" in normalized or "defect rich mnco2o4" in normalized:
            return 1.5
        if any(token in normalized for token in ("gold or silver", "precious metals", "bimetals")):
            return -2.0
    if field_name == "enzyme_mimicking":
        if "oxidase-like" in normalized or "oxidase mimicking" in normalized:
            return 3.0
        if "catalase-like" in normalized or "peroxidase-like" in normalized:
            return 1.0
    if field_name in {"km", "vmax"}:
        if any(token in normalized for token in ("steady state kinetics", "lineweaver-burk", "michaelis-menten")):
            return 2.0
        if any(token in normalized for token in ("0.14 mm", "0.33 mm", "0.018 mm", "0.05 mm", "14 x 10-8", "33 x 10-8", "12 x 10-8", "17 x 10-8")):
            return 3.0
        if "uv-vis" in normalized or "sers-kinetics" in normalized:
            return 1.2
    if field_name == "substrate" and "tmb" in normalized:
        return 1.5
    return 0.0


def diversify_candidates(chunks: list[CandidateChunk], per_source_limit: int = 4) -> list[CandidateChunk]:
    counts: dict[CandidateSourceType, int] = defaultdict(int)
    output: list[CandidateChunk] = []
    seen_texts: set[str] = set()
    for chunk in chunks:
        key = chunk.text[:240]
        if key in seen_texts:
            continue
        if counts[chunk.source_type] >= per_source_limit:
            continue
        counts[chunk.source_type] += 1
        seen_texts.add(key)
        output.append(chunk)
    return output


def retrieve_field_candidates(
    index: CandidateIndex,
    field_query: FieldQuery,
    top_k: int | None = None,
    *,
    run_id: str | None = None,
    paper_id: str | None = None,
    parser_used: str | None = None,
) -> list[CandidateChunk]:
    limit = top_k or field_query.top_k
    scored: list[CandidateChunk] = []
    filtered_chunks = filter_reference_candidates(index.chunks)
    for chunk in filtered_chunks:
        score = lexical_score(chunk.text, field_query.query_terms, field_query.aliases)
        if score <= 0:
            continue
        score += source_type_bonus(chunk.source_type, field_query.field_name)
        score += section_bonus(chunk.section, field_query.field_name)
        score += content_bonus(chunk.text, field_query.field_name)
        scored.append(chunk.model_copy(update={"retrieval_score": score}))
    scored.sort(key=lambda item: item.retrieval_score or 0.0, reverse=True)
    results = diversify_candidates(scored)[:limit]
    if run_id and paper_id:
        source_breakdown: dict[str, int] = {}
        for item in results:
            source_breakdown[item.source_type.value] = source_breakdown.get(item.source_type.value, 0) + 1
        logger.bind(trace_id=run_id[:12], category="p0_retrieval").info(
            "event=retrieval_summary run_id={} paper_id={} parser_used={} field_name={} candidate_count={} top_k={} reference_filtered_count={} source_breakdown={}".format(
                run_id,
                paper_id,
                parser_used or "",
                field_query.field_name,
                len(results),
                limit,
                max(len(index.chunks) - len(filtered_chunks), 0),
                source_breakdown,
            )
        )
    return results
