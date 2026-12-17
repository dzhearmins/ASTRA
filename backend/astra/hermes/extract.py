"""Bounded SIM announcement extraction. Data fields never grant permissions."""

import json
import tempfile
import unicodedata

_LIMITS = {"title": 100, "fact": 200, "inference": 200, "uncertainty": 120, "priority": 1}


def _fields(pairs: list[tuple[str, object]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in pairs:
        if key not in _LIMITS or key in result or not isinstance(value, str):
            raise ValueError("invalid_fields")
        if not value.strip() or len(value) > _LIMITS[key]:
            raise ValueError("invalid_text")
        if any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value):
            raise ValueError("invalid_character")
        result[key] = value
    if result.keys() != _LIMITS.keys() or result["priority"] not in {"S", "A", "B", "C", "D"}:
        raise ValueError("invalid_fields")
    return result


def extract(raw: bytes) -> dict[str, str]:
    """Accept only the offline JSON schema; never retain raw input or parser errors."""
    if type(raw) is not bytes or not 0 < len(raw) <= 16 * 1024:
        raise ValueError("invalid_payload")
    try:
        with tempfile.TemporaryFile(mode="w+b") as document:
            document.write(raw)
            document.seek(0)
            result = json.loads(document.read().decode("utf-8"), object_pairs_hook=_fields)
            if isinstance(result, dict):
                return result
    except (ValueError, RecursionError, OSError):
        # Raise outside the handler: even __context__ must not retain a decoder's input.
        pass
    raise ValueError("invalid_document")
