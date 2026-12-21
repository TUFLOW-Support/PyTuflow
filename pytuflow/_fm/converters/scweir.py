from __future__ import annotations

import typing
from collections import OrderedDict

from .weir import Weir


if typing.TYPE_CHECKING:
    from ..parsers.units.handler import Handler


class Scweir(Weir):

    @staticmethod
    def complete_unit_type_name() -> str:
        return 'SCWEIR_'

    def map_nwk_attributes(self, field_map: dict, unit: 'Handler') -> OrderedDict:
        d = super().map_nwk_attributes(field_map, unit)
        d['Type'] = 'WR'
        d['Height_or_WF'] = unit.cc
        return d
