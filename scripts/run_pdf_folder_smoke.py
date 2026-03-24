from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.run_direct_p0_smoke import run_direct_p0_smoke


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run direct P0 smoke path for all PDFs in a folder.")
    parser.add_argument("--input-dir", required=True, help="Folder containing PDF files")
    parser.add_argument("--pattern", default="*.pdf", help="Glob pattern inside the folder")
    parser.add_argument("--preferred-parser", default="auto", choices=["auto", "pymupdf", "docling", "mineru"])
    parser.add_argument("--copy-mode", default="auto", choices=["auto", "force", "off"])
    parser.add_argument("--mode", default="heuristic", choices=["heuristic", "llm", "auto"])
    parser.add_argument("--limit", type=int, default=0, help="Optional max number of PDFs to run")
    parser.add_argument("--output", default="", help="Optional JSON report path")
    return parser.parse_args()


def slugify_paper_id(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    return slug or "paper"


def resolve_output_path(output: str) -> Path:
    if output:
        return Path(output).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    return (PROJECT_ROOT / "artifacts" / "batch_reports" / f"pdf_folder_smoke_{stamp}.json").resolve()


def build_run_list(input_dir: Path, pattern: str, limit: int) -> list[Path]:
    pdfs = sorted(path for path in input_dir.glob(pattern) if path.is_file())
    if limit > 0:
        pdfs = pdfs[:limit]
    return pdfs


def make_unique_paper_id(path: Path, used: set[str]) -> str:
    base = slugify_paper_id(path.stem)
    candidate = base
    index = 2
    while candidate in used:
        candidate = f"{base}_{index}"
        index += 1
    used.add(candidate)
    return candidate


def summarize_runs(results: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts = Counter(item.get("final_status", "unknown") for item in results)
    parser_counts = Counter(item.get("parser_used", "unknown") for item in results)
    review_total = sum(int(item.get("review_task_count") or 0) for item in results)
    success_like = {"success", "success_empty_or_non_target", "partial_success"}
    failed = [item for item in results if item.get("final_status") not in success_like]
    return {
        "total_pdfs": len(results),
        "status_counts": dict(status_counts),
        "parser_counts": dict(parser_counts),
        "review_task_total": review_total,
        "failed_papers": [
            {
                "paper_id": item.get("paper_id"),
                "pdf_path": item.get("original_pdf_path"),
                "error_stage": item.get("error_stage"),
                "error_message": item.get("error_message"),
            }
            for item in failed
        ],
    }


def print_progress(index: int, total: int, path: Path, paper_id: str) -> None:
    print(json.dumps({
        "event": "batch_progress",
        "index": index,
        "total": total,
        "paper_id": paper_id,
        "pdf_path": str(path),
    }, ensure_ascii=False))


def main() -> int:
    args = parse_args()
    input_dir = Path(args.input_dir).expanduser().resolve()
    if not input_dir.exists() or not input_dir.is_dir():
        print(json.dumps({"status": "error", "error": f"Input directory not found: {input_dir}"}, ensure_ascii=False))
        return 1

    pdfs = build_run_list(input_dir, args.pattern, args.limit)
    if not pdfs:
        print(json.dumps({"status": "error", "error": f"No PDFs matched pattern {args.pattern} in {input_dir}"}, ensure_ascii=False))
        return 1

    used_ids: set[str] = set()
    results: list[dict[str, Any]] = []
    output_path = resolve_output_path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    for index, pdf_path in enumerate(pdfs, start=1):
        paper_id = make_unique_paper_id(pdf_path, used_ids)
        print_progress(index, len(pdfs), pdf_path, paper_id)
        summary = run_direct_p0_smoke(
            pdf_path=str(pdf_path),
            paper_id=paper_id,
            preferred_parser=args.preferred_parser,
            copy_mode=args.copy_mode,
            mode=args.mode,
        )
        results.append(summary)

    report = {
        "created_at": datetime.now().isoformat(),
        "input_dir": str(input_dir),
        "pattern": args.pattern,
        "preferred_parser": args.preferred_parser,
        "copy_mode": args.copy_mode,
        "mode": args.mode,
        "aggregate": summarize_runs(results),
        "results": results,
    }
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "report_path": str(output_path),
        "aggregate": report["aggregate"],
    }, ensure_ascii=False, indent=2))
    return 0 if not report["aggregate"]["failed_papers"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
