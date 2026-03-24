from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class FieldStatus(str, Enum):
    REPORTED = "reported"
    NOT_REPORTED = "not_reported"
    AMBIGUOUS = "ambiguous"
    CONFLICTED = "conflicted"
    INFERRED = "inferred"
    HUMAN_CONFIRMED = "human_confirmed"


class CandidateSourceType(str, Enum):
    TEXT = "text"
    TABLE = "table"
    CAPTION = "caption"
    FIGURE = "figure"


class CanonicalFieldValue(BaseModel):
    value: str | float | None = None
    raw_value: str | float | None = None
    raw_unit: str | None = None
    canonical_unit: str | None = None
    status: FieldStatus = FieldStatus.NOT_REPORTED
    confidence: float = 0.0
    evidence_ids: list[str] = Field(default_factory=list)
    source_types: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EvidenceObject(BaseModel):
    evidence_id: str
    source_type: CandidateSourceType
    page: int | None = None
    section: str | None = None
    block_id: str | None = None
    figure_id: str | None = None
    snippet: str
    raw_html: str | None = None
    parser_name: str | None = None


class CanonicalPaper(BaseModel):
    paper_id: str
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    journal: str | None = None
    doi: str | None = None
    pmid: str | None = None
    abstract: str | None = None
    pdf_path: str | None = None
    source_url: str | None = None


class CanonicalEntity(BaseModel):
    entity_id: str
    nanozyme_type: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)
    role: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)


class CanonicalActivity(BaseModel):
    activity_id: str
    entity_id: str
    enzyme_mimicking: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)
    substrate: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)
    application_field: CanonicalFieldValue | None = None


class CanonicalKinetics(BaseModel):
    kinetic_id: str
    activity_id: str
    assay_method: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)
    km: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)
    vmax: CanonicalFieldValue = Field(default_factory=CanonicalFieldValue)


class VerificationResult(BaseModel):
    verification_id: str
    target_type: Literal["entity", "activity", "kinetics"]
    target_id: str
    field_name: str
    verifier_name: str
    result: Literal["pass", "fail", "review"]
    assigned_status: FieldStatus
    issues: list[str] = Field(default_factory=list)
    review_required: bool = False


class ReviewRef(BaseModel):
    review_task_id: str
    field_name: str
    state: str


class CanonicalRunMetadata(BaseModel):
    run_id: str
    paper_id: str
    pipeline_version: str
    schema_version: str
    model_provider: str | None = None
    model_name: str | None = None
    parser_used: str | None = None
    created_at: str


class CanonicalExtractionDocument(BaseModel):
    paper: CanonicalPaper
    entities: list[CanonicalEntity] = Field(default_factory=list)
    activities: list[CanonicalActivity] = Field(default_factory=list)
    kinetics: list[CanonicalKinetics] = Field(default_factory=list)
    evidences: list[EvidenceObject] = Field(default_factory=list)
    verifications: list[VerificationResult] = Field(default_factory=list)
    run_metadata: CanonicalRunMetadata
    review_refs: list[ReviewRef] = Field(default_factory=list)


class CandidateChunk(BaseModel):
    candidate_id: str
    source_type: CandidateSourceType
    page: int | None = None
    section: str | None = None
    block_id: str | None = None
    figure_id: str | None = None
    text: str
    raw_html: str | None = None
    parser_name: str | None = None
    is_reference: bool = False
    retrieval_score: float | None = None
    metadata: dict = Field(default_factory=dict)


class FieldQuery(BaseModel):
    field_name: str
    aliases: list[str] = Field(default_factory=list)
    query_terms: list[str] = Field(default_factory=list)
    top_k: int = 8


class CandidateIndex(BaseModel):
    paper_id: str
    chunks: list[CandidateChunk] = Field(default_factory=list)
