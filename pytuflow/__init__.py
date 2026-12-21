from __future__ import annotations

import os
import sys
import logging

# sys.path.append(os.path.join(os.path.dirname(__file__), '_fm_to_estry'))
sys.path.append(os.path.join(os.path.dirname(__file__), '_tmf'))

# Setup default logging handler for pytuflow logger.
# If the user has already configured a handler, this block is skipped.
pytuflow_logger = logging.getLogger('pytuflow')
if not pytuflow_logger.hasHandlers():
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter("%(asctime)s %(module)-30s line:%(lineno)-4d %(levelname)-8s %(message)s"))
    ch.setStream(sys.stdout)
    ch.setLevel(logging.WARNING)
    pytuflow_logger.addHandler(ch)


from .TUFLOW import *
from ._outputs import *
from ._tmf import *
from ._fm import GXY, FMDAT
from .util import TuflowBinaries, TuflowFVBinaries, pytuflow_logging, misc
if sys.version_info >= (3, 11):
    from .project import HPCProject, FVProject
from .arr import ArrApiClient, ArrConfig, ArrEngine
# Explicit same-name aliases declare public re-exports to PEP 561 type checkers.
from .validation import (
    ValidationOptions as ValidationOptions,
    ValidationReport as ValidationReport,
    ValidationFinding as ValidationFinding,
    validate_dependencies as validate_dependencies,
)
from .batch_validation import (
    BatchValidationResult as BatchValidationResult,
    validate_batch_inputs as validate_batch_inputs,
)


name = 'PyTuflow'
__version__ = '1.4.0'


def __getattr__(attr):
    if attr in ('HPCProject', 'FVProject') and sys.version_info < (3, 11):
        raise ImportError(f'{attr} requires Python 3.11 or later '
                          f'(running {sys.version_info.major}.{sys.version_info.minor}).')
    raise AttributeError(f"module 'pytuflow' has no attribute '{attr}'")
