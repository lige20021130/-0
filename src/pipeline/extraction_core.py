from __future__ import annotations

from datetime import datetime
from typing import Any
from loguru import logger

from src.models.canonical import (
    CanonicalExtractionDocument,
    CanonicalPaper,
    CanonicalRunMetadata,
    EvidenceObject,
    FieldStatus,
)
from src.pipeline.extractors.activity import extract_activity_fields
from src.pipeline.extractors.kinetics import extract_kinetics_fields
from src.pipeline.extractors.material import extract_material_fields
from src.pipeline.retrieval import build_candidate_index, build_field_queries, retrieve_field_candidates
from src.pipeline.verifiers.activity import verify_activity
from src.pipeline.verifiers.entity import verify_entity
from src.pipeline.verifiers.evidence import verify_evidence_support
from src.pipeline.verifiers.kinetics import verify_kinetics
from src.pipeline.verifiers.units import verify_unit_sanity
from src.utils.structured_llm import get_active_provider_config


def _collect_evidences(candidates: dict[str, list]) -> list[EvidenceObject]:
    seen: set[str] = set()
    evidences: list[EvidenceObject] = []
    for field_candidates in candidates.values():
        for candidate in field_candidates:
            if candidate.candidate_id in seen or candidate.source_type.value == "figure":
                continue
            seen.add(candidate.candidate_id)
            evidences.append(
                EvidenceObject(
                    evidence_id=candidate.candidate_id,
                    source_type=candidate.source_type,
                    page=candidate.page,
                    section=candidate.section,
                    block_id=candidate.block_id,
                    figure_id=candidate.figure_id,
                    snippet=candidate.text,
                    raw_html=candidate.raw_html,
                    parser_name=candidate.parser_name,
                )
            )
    return evidences


def _find_evidences(evidences: list[EvidenceObject], evidence_ids: list[str]) -> list[EvidenceObject]:
    wanted = set(evidence_ids)
    return [evidence for evidence in evidences if evidence.evidence_id in wanted]


def _apply_status(value_obj, verifications):
    statuses = {item.assigned_status for item in verifications}
    if FieldStatus.CONFLICTED in statuses:
        value_obj.status = FieldStatus.CONFLICTED
    elif FieldStatus.AMBIGUOUS in statuses:
        value_obj.status = FieldStatus.AMBIGUOUS
    elif FieldStatus.NOT_REPORTED in statuses:
        value_obj.status = FieldStatus.NOT_REPORTED
    elif FieldStatus.HUMAN_CONFIRMED in statuses:
        value_obj.status = FieldStatus.HUMAN_CONFIRMED
    else:
        value_obj.status = FieldStatus.REPORTED


def run_extraction_core(
    paper_id: str,
    parsed_doc,
    parser_name: str,
    llm_client=None,
    provider_meta: dict[str, Any] | None = None,
    run_id: str | None = None,
    return_debug: bool = False,
) -> CanonicalExtractionDocument | tuple[CanonicalExtractionDocument, dict[str, Any]]:
    provider_meta = provider_meta or get_active_provider_config()
    run_id = run_id or f"{paper_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    logger.bind(trace_id=run_id[:12], category="p0_extract").info(
        "event=extractor_start run_id={} paper_id={} parser_used={} provider={} model={}".format(
            run_id,
            paper_id,
            parser_name,
            provider_meta.get("provider"),
            provider_meta.get("model"),
        )
    )
    index = build_candidate_index(paper_id, parsed_doc, parser_name)
    queries = build_field_queries()
    candidates = {
        field: retrieve_field_candidates(
            index,
            query,
            run_id=run_id,
            paper_id=paper_id,
            parser_used=parser_name,
        )
        for field, query in queries.items()
    }
    retrieval_stats = {
        field: {
            "candidate_count": len(items),
            "source_breakdown": {
                source: sum(1 for item in items if item.source_type.value == source)
                for source in {item.source_type.value for item in items}
            },
        }
        for field, items in candidates.items()
    }

    entity = extract_material_fields(paper_id, candidates["nanozyme_type"], candidates["role"], llm_client)["entities"][0]
    logger.bind(trace_id=run_id[:12], category="p0_extract").info(
        "event=extractor_summary run_id={} paper_id={} parser_used={} field_name=nanozyme_type provider={} model={} value={} status={} evidence_ids={}".format(
            run_id,
            paper_id,
            parser_name,
            provider_meta.get("provider"),
            provider_meta.get("model"),
            entity.nanozyme_type.value,
            entity.nanozyme_type.status.value,
            entity.nanozyme_type.evidence_ids,
        )
    )
    logger.bind(trace_id=run_id[:12], category="p0_extract").info(
        "event=extractor_summary run_id={} paper_id={} parser_used={} field_name=role provider={} model={} value={} status={} evidence_ids={}".format(
            run_id,
            paper_id,
            parser_name,
            provider_meta.get("provider"),
            provider_meta.get("model"),
            entity.role.value,
            entity.role.status.value,
            entity.role.evidence_ids,
        )
    )
    activity = extract_activity_fields(
        paper_id,
        entity.model_dump(),
        candidates["enzyme_mimicking"],
        candidates["substrate"],
        candidates["application_field"],
        llm_client,
    )["activities"][0]
    for field_name, field_obj in (
        ("enzyme_mimicking", activity.enzyme_mimicking),
        ("substrate", activity.substrate),
        ("application_field", activity.application_field),
    ):
        if field_obj is None:
            continue
        logger.bind(trace_id=run_id[:12], category="p0_extract").info(
            "event=extractor_summary run_id={} paper_id={} parser_used={} field_name={} provider={} model={} value={} status={} evidence_ids={}".format(
                run_id,
                paper_id,
                parser_name,
                field_name,
                provider_meta.get("provider"),
                provider_meta.get("model"),
                field_obj.value,
                field_obj.status.value,
                field_obj.evidence_ids,
            )
        )
    kinetics_records = extract_kinetics_fields(
        paper_id,
        entity.model_dump(),
        activity.model_dump(),
        candidates["km"],
        candidates["vmax"],
        llm_client,
    )["kinetics"]
    for kinetics in kinetics_records:
        logger.bind(trace_id=run_id[:12], category="p0_extract").info(
            "event=extractor_summary run_id={} paper_id={} parser_used={} field_name=assay_method provider={} model={} kinetic_id={} value={} status={} evidence_ids={}".format(
                run_id,
                paper_id,
                parser_name,
                provider_meta.get("provider"),
                provider_meta.get("model"),
                kinetics.kinetic_id,
                kinetics.assay_method.value,
                kinetics.assay_method.status.value,
                kinetics.assay_method.evidence_ids,
            )
        )
        for field_name, field_obj in (("km", kinetics.km), ("vmax", kinetics.vmax)):
            logger.bind(trace_id=run_id[:12], category="p0_extract").info(
                "event=extractor_summary run_id={} paper_id={} parser_used={} field_name={} provider={} model={} kinetic_id={} value={} status={} evidence_ids={}".format(
                    run_id,
                    paper_id,
                    parser_name,
                    field_name,
                    provider_meta.get("provider"),
                    provider_meta.get("model"),
                    kinetics.kinetic_id,
                    field_obj.value,
                    field_obj.status.value,
                    field_obj.evidence_ids,
                )
            )

    evidences = _collect_evidences(candidates)
    entity_verifications = verify_entity(
        entity.nanozyme_type,
        entity.role,
        _find_evidences(evidences, entity.nanozyme_type.evidence_ids + entity.role.evidence_ids),
    )
    activity_verifications = verify_activity(
        activity.enzyme_mimicking,
        activity.substrate,
        _find_evidences(evidences, activity.enzyme_mimicking.evidence_ids + activity.substrate.evidence_ids),
        entity.model_dump(),
    )
    kinetics_verifications = []
    support_checks = [
        verify_evidence_support("nanozyme_type", entity.nanozyme_type, _find_evidences(evidences, entity.nanozyme_type.evidence_ids)),
        verify_evidence_support("role", entity.role, _find_evidences(evidences, entity.role.evidence_ids)),
        verify_evidence_support("enzyme_mimicking", activity.enzyme_mimicking, _find_evidences(evidences, activity.enzyme_mimicking.evidence_ids)),
        verify_evidence_support("substrate", activity.substrate, _find_evidences(evidences, activity.substrate.evidence_ids)),
    ]
    unit_checks = []
    for kinetics in kinetics_records:
        kinetics_verifications.extend(
            verify_kinetics(
                kinetics.kinetic_id,
                kinetics.km,
                kinetics.vmax,
                _find_evidences(evidences, kinetics.km.evidence_ids + kinetics.vmax.evidence_ids + kinetics.assay_method.evidence_ids),
                {"substrate": activity.substrate.value, "enzyme_mimicking": activity.enzyme_mimicking.value},
            )
        )
        support_checks.extend(
            [
                verify_evidence_support(
                    "km",
                    kinetics.km,
                    _find_evidences(evidences, kinetics.km.evidence_ids),
                    target_type="kinetics",
                    target_id=kinetics.kinetic_id,
                ),
                verify_evidence_support(
                    "vmax",
                    kinetics.vmax,
                    _find_evidences(evidences, kinetics.vmax.evidence_ids),
                    target_type="kinetics",
                    target_id=kinetics.kinetic_id,
                ),
            ]
        )
        unit_checks.extend(
            [
                verify_unit_sanity("km", kinetics.km, target_id=kinetics.kinetic_id),
                verify_unit_sanity("vmax", kinetics.vmax, target_id=kinetics.kinetic_id),
            ]
        )
    verifications = entity_verifications + activity_verifications + kinetics_verifications + support_checks + unit_checks
    for verification in verifications:
        logger.bind(trace_id=run_id[:12], category="p0_verify").info(
            "event=verifier_summary run_id={} paper_id={} parser_used={} field_name={} verifier_name={} result={} assigned_status={} review_required={} issues={}".format(
                run_id,
                paper_id,
                parser_name,
                verification.field_name,
                verification.verifier_name,
                verification.result,
                verification.assigned_status.value,
                verification.review_required,
                verification.issues,
            )
        )

    _apply_status(entity.nanozyme_type, [item for item in verifications if item.field_name == "nanozyme_type"])
    _apply_status(entity.role, [item for item in verifications if item.field_name == "role"])
    _apply_status(activity.enzyme_mimicking, [item for item in verifications if item.field_name == "enzyme_mimicking"])
    _apply_status(activity.substrate, [item for item in verifications if item.field_name == "substrate"])
    for kinetics in kinetics_records:
        _apply_status(kinetics.km, [item for item in verifications if item.field_name == "km" and item.target_id == kinetics.kinetic_id])
        _apply_status(kinetics.vmax, [item for item in verifications if item.field_name == "vmax" and item.target_id == kinetics.kinetic_id])
    if activity.application_field:
        if activity.application_field.value:
            activity.application_field.status = FieldStatus.REPORTED
        else:
            activity.application_field.status = FieldStatus.NOT_REPORTED

    doc = CanonicalExtractionDocument(
        paper=CanonicalPaper(
            paper_id=paper_id,
            pdf_path=getattr(parsed_doc, "pdf_path", None),
            abstract=(getattr(parsed_doc, "sections", {}) or {}).get("abstract"),
        ),
        entities=[entity],
        activities=[activity],
        kinetics=kinetics_records,
        evidences=evidences,
        verifications=verifications,
        run_metadata=CanonicalRunMetadata(
            run_id=run_id,
            paper_id=paper_id,
            pipeline_version="p0_evidence_first",
            schema_version="canonical_v1",
            model_provider=provider_meta.get("provider"),
            model_name=provider_meta.get("model"),
            parser_used=parser_name,
            created_at=datetime.now().isoformat(),
        ),
    )
    if return_debug:
        return doc, {
            "retrieval_stats": retrieval_stats,
            "extraction_summary": {
                "nanozyme_type": entity.nanozyme_type.model_dump(),
                "role": entity.role.model_dump(),
                "enzyme_mimicking": activity.enzyme_mimicking.model_dump(),
                "substrate": activity.substrate.model_dump(),
                "km": kinetics_records[0].km.model_dump() if kinetics_records else None,
                "vmax": kinetics_records[0].vmax.model_dump() if kinetics_records else None,
                "kinetics_records": [kinetics.model_dump() for kinetics in kinetics_records],
                "application_field": activity.application_field.model_dump() if activity.application_field else None,
            },
            "verification_summary": {
                "total_verifications": len(verifications),
                "reported_count": sum(1 for item in verifications if item.assigned_status == FieldStatus.REPORTED),
                "not_reported_count": sum(1 for item in verifications if item.assigned_status == FieldStatus.NOT_REPORTED),
                "ambiguous_count": sum(1 for item in verifications if item.assigned_status == FieldStatus.AMBIGUOUS),
                "conflicted_count": sum(1 for item in verifications if item.assigned_status == FieldStatus.CONFLICTED),
                "review_required_fields": [item.field_name for item in verifications if item.review_required],
            },
        }
    return doc
