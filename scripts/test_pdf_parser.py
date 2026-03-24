#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.parsers import parse_pdf


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a parser smoke test on a PDF.")
    parser.add_argument("pdf_path", help="Path to the PDF file to inspect")
    parser.add_argument(
        "--preferred",
        choices=["auto", "pymupdf", "docling", "mineru"],
        default="pymupdf",
        help="Preferred parser route",
    )
    args = parser.parse_args()

    pdf_path = Path(args.pdf_path)
    if not pdf_path.exists():
        print(json.dumps({"status": "error", "error": f"PDF not found: {pdf_path}"}))
        return 1

    parsed = parse_pdf(str(pdf_path), preferred=args.preferred)
    summary = {
        "status": "ok" if parsed.total_blocks > 0 else "warning",
        "pdf": str(pdf_path),
        "parser_used": parsed.parser_used,
        "fallback_chain": parsed.fallback_chain,
        "total_pages": parsed.total_pages,
        "total_blocks": parsed.total_blocks,
        "total_tables": parsed.total_tables,
        "total_figures": parsed.total_figures,
        "section_keys": list(parsed.sections)[:10],
        "first_block_preview": parsed.blocks[0].content[:240] if parsed.blocks else "",
        "metadata": parsed.metadata,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if parsed.total_blocks > 0 else 2


if __name__ == "__main__":
    sys.exit(main())
