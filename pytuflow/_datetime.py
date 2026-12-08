"""Internal datetime compatibility for TUFLOW input and results."""

import sys
from datetime import datetime


def _fromisoformat(value: str) -> datetime:
    """Accept the UTC designator on Python versions before 3.11.

    Preserve the native parser for other formats. Only normalise timestamps,
    not date-only strings, which cannot have a UTC designator.
    """
    if sys.version_info < (3, 11) and len(value) > 11 and value.endswith('Z'):
        value = value[:-1] + '+00:00'
    return datetime.fromisoformat(value)
