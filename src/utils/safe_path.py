from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path


RISKY_UNICODE_CHARS = {
    "\u2010",  # hyphen
    "\u2011",  # non-breaking hyphen
    "\u2012",  # figure dash
    "\u2013",  # en dash
    "\u2014",  # em dash
    "\u2212",  # minus sign
    "\u00a0",  # no-break space
}


def has_non_ascii_path(path: str) -> bool:
    return any(ord(ch) > 127 for ch in path)


def has_risky_unicode(path: str) -> bool:
    return any(ch in RISKY_UNICODE_CHARS for ch in path)


def needs_safe_copy(path: str) -> bool:
    return has_non_ascii_path(path) or has_risky_unicode(path)


def _path_fingerprint(path: Path) -> str:
    stat = path.stat()
    payload = f"{path.resolve()}|{stat.st_size}|{int(stat.st_mtime)}"
    return hashlib.sha1(payload.encode("utf-8", errors="ignore")).hexdigest()


def _ascii_safe_name(paper_id: str, fingerprint: str, suffix: str) -> str:
    safe_paper_id = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in paper_id).strip("_")
    safe_paper_id = safe_paper_id or "paper"
    return f"{safe_paper_id}_{fingerprint[:8]}{suffix.lower()}"


def materialize_safe_working_copy(original_path: str, paper_id: str, work_root: str) -> tuple[str, dict]:
    original = Path(original_path).expanduser().resolve()
    if not original.exists():
        raise FileNotFoundError(f"PDF not found: {original}")

    fingerprint = _path_fingerprint(original)
    work_dir = Path(work_root).expanduser().resolve() / "safe_inputs" / fingerprint[:8]
    work_dir.mkdir(parents=True, exist_ok=True)

    working_name = _ascii_safe_name(paper_id, fingerprint, original.suffix or ".pdf")
    working_path = work_dir / working_name
    meta_path = work_dir / f"{working_name}.meta.json"

    reused = False
    if working_path.exists() and meta_path.exists():
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
            if metadata.get("original_path") == str(original) and metadata.get("fingerprint") == fingerprint:
                reused = True
        except Exception:
            reused = False

    if not reused:
        shutil.copy2(original, working_path)
        meta_path.write_text(
            json.dumps(
                {
                    "original_path": str(original),
                    "working_path": str(working_path),
                    "paper_id": paper_id,
                    "fingerprint": fingerprint,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    return str(working_path), {
        "original_path": str(original),
        "working_path": str(working_path),
        "fingerprint": fingerprint,
        "reused": reused,
        "safe_copy_applied": True,
    }
