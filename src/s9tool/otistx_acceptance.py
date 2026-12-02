"""Validate release evidence without equating offline tests with device acceptance.

This checks receipt structure, bindings and file integrity. A reviewer must still
check whether the attached observations support the claimed test result.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path


DEVICE_KINDS = {"DEVICE_TEST", "DEVICE_MANUAL"}


def _load(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _inside(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative:
        raise ValueError("Missing relative evidence path")
    candidate = (root / relative).resolve()
    if Path(relative).is_absolute() or not candidate.is_relative_to(root):
        raise ValueError("Evidence must stay inside evidence_root")
    return candidate


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assess(ledger_path: Path, evidence_root: Path) -> dict:
    """Fail closed on missing, stale, offline-only or altered evidence."""
    root = evidence_root.resolve()
    ledger = _load(ledger_path)
    issues: list[str] = []
    release_id = ledger.get("release_id")
    artifacts = ledger.get("release_artifacts")
    if not isinstance(release_id, str) or not release_id.strip():
        issues.append("release_id: not assigned")
    artifact_hashes: set[str] = set()
    if not isinstance(artifacts, list) or not artifacts:
        issues.append("release_artifacts: no release build supplied")
    else:
        for index, artifact in enumerate(artifacts):
            try:
                path = _inside(root, artifact["path"])
                actual = _digest(path)
                if actual != artifact["sha256"]:
                    raise ValueError("Release artifact checksum mismatch")
                artifact_hashes.add(actual)
            except (OSError, ValueError, KeyError, TypeError) as error:
                issues.append(f"release_artifacts[{index}]: {error}")
    rows = ledger.get("dod")
    if not isinstance(rows, list):
        rows = []
    ids = [row.get("id") if isinstance(row, dict) else None for row in rows]
    if len(rows) != 12 or any(type(i) is not int for i in ids) or set(ids) != set(range(1, 13)):
        issues.append("dod: require exactly one entry for each ID 1..12")
    for row in rows:
        if not isinstance(row, dict):
            issues.append("dod: invalid row")
            continue
        label = f"DoD {row.get('id')}"
        if row.get("status") != "PASS":
            issues.append(f"{label}: {row.get('status', 'NOT_RUN')}")
            continue
        receipts = row.get("receipts")
        if not isinstance(receipts, list) or not receipts:
            issues.append(f"{label}: missing device receipts")
            continue
        for relative in receipts:
            try:
                receipt = _load(_inside(root, relative))
                if receipt.get("kind") not in DEVICE_KINDS:
                    raise ValueError("Offline/fixture/build output is not device acceptance")
                if receipt.get("result") != "PASS" or receipt.get("release_id") != release_id:
                    raise ValueError("Result or release binding mismatch")
                if row["id"] not in receipt.get("dod_ids", []):
                    raise ValueError("Receipt does not cover this DoD")
                for field in ("run_id", "device_id", "boot_id", "rom_build_id", "collector_version", "reviewer", "review_notes"):
                    value = receipt.get(field)
                    if not isinstance(value, str) or not value.strip():
                        raise ValueError(f"Missing {field}")
                if type(receipt.get("generation")) is not int or receipt["generation"] < 0:
                    raise ValueError("Missing or invalid generation")
                observed = datetime.fromisoformat(receipt["observed_at"])
                if observed.utcoffset() is None:
                    raise ValueError("Observation time must include timezone")
                subjects = receipt.get("subject_sha256")
                if not isinstance(subjects, list) or not subjects or not set(subjects).issubset(artifact_hashes):
                    raise ValueError("Receipt must bind to supplied release artifacts")
                logs = receipt.get("logs")
                if not isinstance(logs, list) or not logs:
                    raise ValueError("Missing original observation logs")
                for log in logs:
                    log_path = _inside(root, log["path"])
                    if log_path.stat().st_size == 0 or _digest(log_path) != log["sha256"]:
                        raise ValueError("Observation log is empty or checksum mismatched")
            except (OSError, ValueError, KeyError, TypeError) as error:
                issues.append(f"{label}: {error}")
    return {
        "status": "EVIDENCE_COMPLETE_REQUIRES_REVIEW" if not issues else "NOT_READY",
        "issues": issues,
        "device_acceptance_granted": False,
        "limitation": "Integrity checks do not prove observations are authentic or sufficient; human review remains required.",
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--evidence-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = assess(args.ledger, args.evidence_root)
    except (OSError, ValueError) as error:
        report = {"status": "NOT_READY", "issues": [str(error)], "device_acceptance_granted": False}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "EVIDENCE_COMPLETE_REQUIRES_REVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
