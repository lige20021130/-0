from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.agents.database_agent import get_sqlite_conn, init_sqlite_tables
from src.parsers import parse_pdf
from src.pipeline.extraction_core import run_extraction_core
from src.storage.canonical_store import save_canonical_document
from src.storage.legacy_export import append_structured_record_from_canonical, export_canonical_to_legacy
from src.storage.review_store import create_review_tasks_for_document
from src.utils.safe_path import has_non_ascii_path, has_risky_unicode, materialize_safe_working_copy, needs_safe_copy
from src.utils.structured_llm import get_active_provider_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run direct P0 smoke path for one PDF.")
    parser.add_argument("--pdf-path", required=True)
    parser.add_argument("--paper-id", required=True)
    parser.add_argument("--preferred-parser", default="auto", choices=["auto", "pymupdf", "docling", "mineru"])
    parser.add_argument("--copy-mode", default="auto", choices=["auto", "force", "off"])
    parser.add_argument("--mode", default="heuristic", choices=["heuristic", "llm", "auto"])
    return parser.parse_args()


def init_run_context(paper_id: str) -> dict[str, Any]:
    created_at = datetime.now().isoformat()
    run_id = f"{paper_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    run_dir = PROJECT_ROOT / "artifacts" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return {"run_id": run_id, "paper_id": paper_id, "run_dir": run_dir, "created_at": created_at}


def init_smoke_logger(run_ctx: dict[str, Any]):
    log_path = run_ctx["run_dir"] / "run.log"
    sink_id = logger.add(str(log_path), level="INFO", encoding="utf-8")
    return logger.bind(trace_id=run_ctx["run_id"][:12], category="direct_smoke"), sink_id


def prepare_safe_pdf_path(
    original_pdf_path: str,
    paper_id: str,
    copy_mode: str,
    logger_,
    *,
    run_id: str,
) -> tuple[str, dict[str, Any]]:
    original = str(Path(original_pdf_path).expanduser().resolve())
    risky = needs_safe_copy(original)
    path_meta = {
        "original_pdf_path": original,
        "working_pdf_path": original,
        "original_path": original,
        "working_path": original,
        "path_risk_detected": risky,
        "safe_copy_applied": False,
        "has_non_ascii": has_non_ascii_path(original),
        "has_risky_unicode": has_risky_unicode(original),
    }
    if copy_mode == "off":
        return original, path_meta
    if copy_mode == "force" or (copy_mode == "auto" and risky):
        working_pdf_path, copy_meta = materialize_safe_working_copy(
            original,
            paper_id,
            str(PROJECT_ROOT / "artifacts"),
        )
        path_meta.update(copy_meta)
        path_meta["working_pdf_path"] = working_pdf_path
        logger_.info(
            "event=safe_copy_applied run_id={} paper_id={} original_pdf_path={} working_pdf_path={} reused={}".format(
                run_id,
                paper_id,
                original,
                working_pdf_path,
                copy_meta["reused"],
            )
        )
        return working_pdf_path, path_meta
    return original, path_meta


def run_parse_stage(
    original_pdf_path: str,
    pdf_path: str,
    preferred_parser: str,
    run_ctx: dict[str, Any],
    logger_,
) -> tuple[Any, dict[str, Any]]:
    logger_.info(
        "event=parse_start run_id={} paper_id={} original_pdf_path={} working_pdf_path={} preferred_parser={}".format(
            run_ctx["run_id"],
            run_ctx["paper_id"],
            original_pdf_path,
            pdf_path,
            preferred_parser,
        )
    )
    parsed_doc = parse_pdf(pdf_path, preferred=preferred_parser)
    parse_stats = {
        "pages": parsed_doc.total_pages,
        "blocks": parsed_doc.total_blocks,
        "tables": parsed_doc.total_tables,
        "figures": parsed_doc.total_figures,
        "sections": list((parsed_doc.sections or {}).keys()),
        "latency_ms": parsed_doc.latency_ms,
    }
    logger_.info(
        "event=parse_success run_id={} paper_id={} parser_used={} pages={} blocks={} tables={} figures={}".format(
            run_ctx["run_id"],
            run_ctx["paper_id"],
            parsed_doc.parser_used,
            parsed_doc.total_pages,
            parsed_doc.total_blocks,
            parsed_doc.total_tables,
            parsed_doc.total_figures,
        )
    )
    return parsed_doc, parse_stats


def run_extraction_stage(parsed_doc, run_ctx: dict[str, Any], logger_, *, extractor_mode: str) -> tuple[Any, dict[str, Any]]:
    provider_meta = get_active_provider_config()
    canonical_doc, debug = run_extraction_core(
        paper_id=run_ctx["paper_id"],
        parsed_doc=parsed_doc,
        parser_name=parsed_doc.parser_used,
        llm_client={"mode": extractor_mode},
        run_id=run_ctx["run_id"],
        return_debug=True,
        provider_meta=provider_meta,
    )
    logger_.info(
        "event=extract_success run_id={} paper_id={} parser_used={} provider={} model={}".format(
            run_ctx["run_id"],
            run_ctx["paper_id"],
            parsed_doc.parser_used,
            provider_meta.get("provider"),
            provider_meta.get("model"),
        )
    )
    return canonical_doc, {
        "provider": provider_meta.get("provider"),
        "model": provider_meta.get("model"),
        **debug,
    }


def _llm_mode_to_extractor_mode(mode: str) -> str:
    if mode == "heuristic":
        return "heuristic_only"
    if mode == "llm":
        return "strict_llm"
    if mode == "auto":
        return "strict_llm"
    raise ValueError(f"Unsupported mode: {mode}")


def run_direct_p0_smoke(
    *,
    pdf_path: str,
    paper_id: str,
    preferred_parser: str = "auto",
    copy_mode: str = "auto",
    mode: str = "heuristic",
) -> dict[str, Any]:
    run_ctx = init_run_context(paper_id)
    log, sink_id = init_smoke_logger(run_ctx)
    summary: dict[str, Any] = {
        "run_id": run_ctx["run_id"],
        "original_pdf_path": pdf_path,
        "working_pdf_path": pdf_path,
        "paper_id": paper_id,
        "preferred_parser": preferred_parser,
        "requested_mode": mode,
        "effective_mode": None,
        "fallback_used": False,
        "fallback_reason": None,
        "parser_used": None,
        "provider": None,
        "model": None,
        "parse_stats": {},
        "retrieval_stats": {},
        "extraction_summary": {},
        "verification_summary": {},
        "canonical_saved": False,
        "legacy_exported": False,
        "structured_record_written": False,
        "review_task_count": 0,
        "sqlite_validation": {},
        "final_status": "failure",
        "error_stage": None,
        "error_message": None,
        "created_at": run_ctx["created_at"],
    }
    canonical_doc = None
    try:
        working_pdf_path, path_meta = prepare_safe_pdf_path(
            pdf_path,
            paper_id,
            copy_mode,
            log,
            run_id=run_ctx["run_id"],
        )
        summary["original_pdf_path"] = path_meta["original_path"]
        summary["working_pdf_path"] = path_meta["working_path"]

        parsed_doc, parse_stats = run_parse_stage(
            summary["original_pdf_path"],
            working_pdf_path,
            preferred_parser,
            run_ctx,
            log,
        )
        summary["parser_used"] = parsed_doc.parser_used
        summary["parse_stats"] = parse_stats

        try:
            canonical_doc, extraction_debug = run_extraction_stage(
                parsed_doc,
                run_ctx,
                log,
                extractor_mode=_llm_mode_to_extractor_mode(mode),
            )
            summary["effective_mode"] = "heuristic" if mode == "heuristic" else "llm"
        except Exception as exc:
            if mode == "auto":
                summary["fallback_used"] = True
                summary["fallback_reason"] = str(exc)
                log.warning(
                    "event=extract_fallback run_id={} paper_id={} requested_mode=auto fallback_to=heuristic reason={}".format(
                        run_ctx["run_id"],
                        paper_id,
                        str(exc),
                    )
                )
                canonical_doc, extraction_debug = run_extraction_stage(
                    parsed_doc,
                    run_ctx,
                    log,
                    extractor_mode="heuristic_only",
                )
                summary["effective_mode"] = "heuristic"
            else:
                raise

        summary["provider"] = extraction_debug["provider"]
        summary["model"] = extraction_debug["model"]
        summary["retrieval_stats"] = extraction_debug["retrieval_stats"]
        summary["extraction_summary"] = extraction_debug["extraction_summary"]
        summary["verification_summary"] = extraction_debug["verification_summary"]

        storage_result = run_storage_stage(canonical_doc, run_ctx, log)
        summary["canonical_saved"] = storage_result["canonical_saved"]
        summary["legacy_exported"] = storage_result["legacy_exported"]
        summary["structured_record_written"] = storage_result["structured_record_written"]
        summary["review_task_count"] = storage_result["review_task_count"]

        summary["sqlite_validation"] = validate_sqlite_outputs(paper_id, run_ctx["run_id"])
        summary["final_status"] = compute_final_status(
            summary["canonical_saved"],
            summary["legacy_exported"],
            summary["structured_record_written"],
            summary["error_stage"],
            summary["extraction_summary"],
        )
    except Exception as exc:
        if not summary["error_stage"]:
            if not summary["parse_stats"]:
                summary["error_stage"] = "parse"
            elif not summary["extraction_summary"] and not summary["fallback_used"]:
                summary["error_stage"] = "extract"
            elif not summary["canonical_saved"]:
                summary["error_stage"] = "storage"
            else:
                summary["error_stage"] = "unknown"
        summary["error_message"] = str(exc)
        if summary["effective_mode"] is None:
            summary["effective_mode"] = "heuristic" if mode == "heuristic" else "llm"
        summary["final_status"] = compute_final_status(
            summary["canonical_saved"],
            summary["legacy_exported"],
            summary["structured_record_written"],
            summary["error_stage"],
            summary["extraction_summary"],
        )
        log.exception(
            "event=direct_p0_run_summary run_id={} paper_id={} parser_used={} provider={} model={} requested_mode={} effective_mode={} fallback_used={} final_status={} error_stage={} error_message={}".format(
                run_ctx["run_id"],
                paper_id,
                summary.get("parser_used"),
                summary.get("provider"),
                summary.get("model"),
                summary.get("requested_mode"),
                summary.get("effective_mode"),
                summary.get("fallback_used"),
                summary["final_status"],
                summary["error_stage"],
                summary["error_message"],
            )
        )
    finally:
        if canonical_doc is not None:
            write_json(run_ctx["run_dir"] / "canonical_snapshot.json", canonical_doc.model_dump())
        write_json(run_ctx["run_dir"] / "sqlite_validation.json", summary.get("sqlite_validation", {}))
        write_json(run_ctx["run_dir"] / "run_summary.json", summary)
        log.info(
            "event=direct_p0_run_summary run_id={} paper_id={} parser_used={} provider={} model={} requested_mode={} effective_mode={} fallback_used={} final_status={} error_stage={} error_message={}".format(
                run_ctx["run_id"],
                paper_id,
                summary.get("parser_used"),
                summary.get("provider"),
                summary.get("model"),
                summary.get("requested_mode"),
                summary.get("effective_mode"),
                summary.get("fallback_used"),
                summary["final_status"],
                summary.get("error_stage"),
                summary.get("error_message"),
            )
        )
        print_terminal_summary(summary)
        logger.remove(sink_id)
    return summary


def run_storage_stage(canonical_doc, run_ctx: dict[str, Any], logger_) -> dict[str, Any]:
    init_sqlite_tables()
    conn = get_sqlite_conn()
    result = {
        "canonical_saved": False,
        "legacy_exported": False,
        "structured_record_written": False,
        "review_task_count": 0,
        "review_ids": [],
    }
    try:
        save_canonical_document(canonical_doc, conn)
        result["canonical_saved"] = True
        export_result = export_canonical_to_legacy(canonical_doc, conn)
        result["legacy_exported"] = export_result.get("status") == "success"
        append_structured_record_from_canonical(canonical_doc, conn)
        result["structured_record_written"] = True
        review_ids = create_review_tasks_for_document(canonical_doc, conn)
        result["review_task_count"] = len(review_ids)
        result["review_ids"] = review_ids
    finally:
        conn.close()
    return result


def validate_sqlite_outputs(paper_id: str, run_id: str) -> dict[str, Any]:
    conn = get_sqlite_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    validations = {}
    cursor.execute("PRAGMA table_info(nanozyme_data)")
    nanozyme_columns = {row["name"] for row in cursor.fetchall()}
    if {"composition", "size_nm"}.issubset(nanozyme_columns):
        nanozyme_sql = "SELECT paper_id, nanozyme_type, composition FROM nanozyme_data WHERE paper_id = ?"
    else:
        nanozyme_sql = "SELECT paper_id, nanozyme_type, enzyme_activity, substrate, km, vmax, application FROM nanozyme_data WHERE paper_id = ?"
    queries = {
        "papers": ("SELECT paper_id, title, extraction_status, overall_confidence, conflict_count FROM papers WHERE paper_id = ?", (paper_id,)),
        "nanozyme_data": (nanozyme_sql, (paper_id,)),
        "kinetics_data": ("SELECT paper_id, substrate, assay_method, km_mM, vmax_uM_s, enzyme_mimicking FROM kinetics_data WHERE paper_id = ?", (paper_id,)),
        "structured_records": ("SELECT paper_id, run_id, schema_version, review_state, evidence_count FROM structured_records WHERE paper_id = ? ORDER BY id DESC LIMIT 1", (paper_id,)),
        "canonical_documents": ("SELECT run_id, paper_id, schema_version, created_at FROM canonical_documents WHERE run_id = ?", (run_id,)),
        "review_tasks": ("SELECT review_task_id, field_name, proposed_status, state FROM review_tasks WHERE run_id = ?", (run_id,)),
    }
    try:
        for table_name, (sql, params) in queries.items():
            try:
                cursor.execute(sql, params)
                rows = [dict(row) for row in cursor.fetchall()]
                validations[table_name] = {
                    "query_success": True,
                    "row_count": len(rows),
                    "rows": rows,
                    "status": "success" if rows or table_name == "review_tasks" else "failure",
                }
            except Exception as exc:
                validations[table_name] = {
                    "query_success": False,
                    "row_count": 0,
                    "rows": [],
                    "status": "failure",
                    "error": str(exc),
                }
    finally:
        conn.close()
    return validations


def compute_final_status(canonical_saved: bool, legacy_exported: bool, structured_record_written: bool, error_stage: str | None, extraction_summary: dict | None) -> str:
    if error_stage == "parse":
        return "failure"
    if canonical_saved and legacy_exported and structured_record_written:
        non_empty = [
            (extraction_summary or {}).get(name, {}).get("value")
            for name in ("nanozyme_type", "enzyme_mimicking", "substrate", "km", "vmax")
        ]
        return "success" if any(value not in (None, "", []) for value in non_empty) else "success_empty_or_non_target"
    if canonical_saved or legacy_exported:
        return "partial_success"
    return "failure"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def print_terminal_summary(summary: dict[str, Any]) -> None:
    print(json.dumps({
        "run_id": summary["run_id"],
        "paper_id": summary["paper_id"],
        "parser_used": summary.get("parser_used"),
        "final_status": summary["final_status"],
        "error_stage": summary.get("error_stage"),
        "error_message": summary.get("error_message"),
        "canonical_saved": summary.get("canonical_saved"),
        "legacy_exported": summary.get("legacy_exported"),
        "structured_record_written": summary.get("structured_record_written"),
        "review_task_count": summary.get("review_task_count"),
    }, ensure_ascii=False, indent=2))


def main() -> int:
    args = parse_args()
    summary = run_direct_p0_smoke(
        pdf_path=args.pdf_path,
        paper_id=args.paper_id,
        preferred_parser=args.preferred_parser,
        copy_mode=args.copy_mode,
        mode=args.mode,
    )
    return 0 if summary["final_status"] in {"success", "success_empty_or_non_target", "partial_success"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
