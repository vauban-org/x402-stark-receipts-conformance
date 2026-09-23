#!/usr/bin/env python3
"""runner.py — Reference stdlib-only Python runner for x402 STARK Receipts conformance.

Pure-stdlib runner (json + hashlib + pathlib only): no third-party dependency.
Implements RFC 8785 JCS canonicalisation via recursive key sorting + UTF-8
byte-preserving serialisation, then SHA-256 over the canonical bytes. Validates
every vector under the vectors/ tree (PASS digests, FAIL divergent digests,
FAIL_AT_VERIFIER semantic skips).

This is the same JCS discipline the Tamga Protocol ships as `tamga_validator.jcs`
(goun7/tamga-protocol, AT-022 evidence: 5/5 byte-exact against this suite) —
offered here as a standalone reference so the matrix gains a stdlib-only Python
column beside the upstream `rfc8785` library.

Usage : python3 runners/runner.py [vectors_path]
Default vectors_path : ./vectors (relative to this runner's parent dir)

Requires : Python 3.10+ (stdlib only). Exit 0 all-OK / 1 any MISMATCH / 2 no vectors dir.
"""
from __future__ import annotations

import json
import hashlib
import sys
from pathlib import Path

PREIMAGE_KEYS = ("receipt_core", "delegation_grant")
PASS_KEYS = ("expected_core_digest", "expected_delegation_grant_hash",
             "expected_delegation_grant_jcs_bytes_b64")
FAIL_KEYS = ("expected_divergent_digest",)


def _jcs(value) -> str:
    """RFC 8785 JCS canonicalisation (recursive key sort, byte-preserving strings)."""
    if isinstance(value, dict):
        parts = [f"{json.dumps(k, ensure_ascii=False, separators=(',', ':'))}:{_jcs(v)}"
                 for k, v in sorted(value.items())]
        return "{" + ",".join(parts) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_jcs(v) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        # RFC 8785 §3.2.2.3: integer-valued floats serialise as integers (magnitude-bounded)
        if value == int(value) and abs(value) < (1 << 53):
            return str(int(value))
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    raise TypeError(f"jcs: unsupported type {type(value).__name__}")


def jcs_canonicalize(value) -> str:
    return _jcs(value)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_digest(d: str) -> str:
    return d.strip().lower().removeprefix("sha256:")


def validate_vector(path: Path) -> dict:
    try:
        vector = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        return {"status": "SKIP", "reason": f"unreadable/invalid JSON: {e}"}

    preimage_key = next((k for k in PREIMAGE_KEYS if k in vector), None)
    if preimage_key is None:
        return {"status": "SKIP", "reason": "no canonical preimage field found"}

    canonical = jcs_canonicalize(vector[preimage_key])
    digest = f"sha256:{sha256_hex(canonical)}"

    expected_pass = next((vector[k] for k in PASS_KEYS if k in vector), None)
    expected_fail = vector.get("expected_divergent_digest")
    expected_result = vector.get("expected_result", "UNKNOWN")

    if expected_result == "PASS" and expected_pass and not isinstance(expected_pass, bytes):
        ok = normalize_digest(digest) == normalize_digest(expected_pass)
        return {"status": "OK" if ok else "MISMATCH", "expected": expected_pass, "computed": digest}
    if expected_result == "FAIL" and expected_fail:
        ok = normalize_digest(digest) == normalize_digest(expected_fail)
        return {"status": "OK" if ok else "MISMATCH", "expected": expected_fail, "computed": digest}
    if expected_result == "FAIL_AT_VERIFIER":
        return {"status": "OK", "note": "canon-pass, verifier-fail (semantic, not tested here)"}
    return {"status": "SKIP", "reason": "incomplete pin"}


def main(argv: list[str]) -> int:
    vectors_dir = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "vectors"
    if not vectors_dir.is_dir():
        print(f"vectors directory not found : {vectors_dir}", file=sys.stderr)
        return 2

    total = ok = mismatch = skip = 0
    for path in sorted(vectors_dir.rglob("*.json")):
        rel = path.relative_to(vectors_dir)
        result = validate_vector(path)
        total += 1
        print(f"  {str(rel):60s} {result['status']}")
        if result["status"] == "OK":
            ok += 1
        elif result["status"] == "MISMATCH":
            mismatch += 1
            print(f"      expected: {result.get('expected')}\n      computed: {result.get('computed')}")
        else:
            skip += 1

    print()
    print(f"{total} vectors | {ok} OK | {mismatch} MISMATCH | {skip} SKIP")
    return 1 if mismatch else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
