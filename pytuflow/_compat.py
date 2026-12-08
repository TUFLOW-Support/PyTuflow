"""Compatibility settings for contribution-owned dataclasses.

Python 3.9 dataclasses do not accept the slots keyword. Preserve the same
frozen/mutable record contracts while retaining slots on Python 3.10+.
"""

import sys

DATACLASS_SLOTS: dict[str, bool] = {"slots": True} if sys.version_info >= (3, 10) else {}
