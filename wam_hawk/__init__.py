"""Top-level package for wam_hawk.

Exports the public API: :class:`Hawk`, :class:`HawkBlockedError`, data model
classes, and version information.
"""

from .hawk import Hawk
from .interceptor import HawkBlockedError
from .models import Action, RuntimeAlert, RuntimeEvent, Severity
from .__version__ import __version__

__all__ = [
    "Hawk",
    "HawkBlockedError",
    "RuntimeAlert",
    "RuntimeEvent",
    "Action",
    "Severity",
    "__version__",
]
