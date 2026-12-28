"""Pseudonymisation and date shifting. The key is PHI-equivalent: it is passed as a query
parameter, never written to a table, a file or a log.

HMAC-SHA256 is computed inside DuckDB from the standard construction
H((K ^ opad) || H((K ^ ipad) || m)), so 300k encounter IDs hash in one vectorised pass.
tests/test_privacy.py pins it to Python's hmac module.
"""

from __future__ import annotations

import hashlib
import hmac
import re

BLOCK = 64


def pads(key: bytes) -> dict[str, bytes]:
    """The two HMAC pad blobs, as named query parameters $ipad and $opad."""
    if len(key) > BLOCK:
        key = hashlib.sha256(key).digest()
    key = key.ljust(BLOCK, b"\0")
    return {"ipad": bytes(b ^ 0x36 for b in key), "opad": bytes(b ^ 0x5C for b in key)}


def hmac_sql(message: str) -> str:
    """SQL for the HMAC-SHA256 hex digest of a VARCHAR expression, using $ipad and $opad."""
    return f"sha256($opad || unhex(sha256($ipad || encode({message}))))"


def pseudo_id_sql(src_id: str) -> str:
    """'P-' + first 12 hex characters of HMAC(key, src_patient_id)."""
    return f"'P-' || left({hmac_sql(src_id)}, 12)"


def offset_days_sql(src_id: str) -> str:
    """int(HMAC(key, src_patient_id)[:8], 16) % 731 - 365, so within one year either way."""
    return f"CAST(('0x' || left({hmac_sql(src_id)}, 8))::UBIGINT % 731 AS INTEGER) - 365"


def tag_sql(kind: str, src_id: str) -> str:
    """Pseudonym for a non-patient ID. The kind prefix keeps it unlinkable to patient pseudonyms."""
    return f"'{kind[0].upper()}-' || left({hmac_sql(f"'{kind}|' || {src_id}")}, 12)"


# Python reference implementations, used by tests to check the SQL.
def pseudo_id(key: bytes, src_id: str) -> str:
    return "P-" + hmac.new(key, src_id.encode(), hashlib.sha256).hexdigest()[:12]


def offset_days(key: bytes, src_id: str) -> int:
    return int(hmac.new(key, src_id.encode(), hashlib.sha256).hexdigest()[:8], 16) % 731 - 365


_REDACT = [
    (re.compile(r"^PATIENT .* not found"), "PATIENT [id] not found"),
    (re.compile(r"=.*?(?=, [A-Z]+=|$)"), "=[withheld]"),  # SR-001 quotes the malformed source value
    (re.compile(r"(does not parse: ).*"), r"\1[withheld]"),
    (re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b"), "[id]"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}Z?)?(?!\d)"), "[date]"),
]


def redact(reason: str) -> str:
    """A quarantine reason or flag detail, safe to show: no source ID, no true date, no malformed raw value.

    silver_quarantine and silver_flags hold true dates by design. They stay inside the boundary; a page gets this.
    """
    for pattern, replacement in _REDACT:
        reason = pattern.sub(replacement, reason)
    return reason
