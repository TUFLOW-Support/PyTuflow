from __future__ import annotations

import contextlib
import typing
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ...._datetime import _fromisoformat
from . import PyDataExtractor
from ..engines import H5Engine, NCEngine


class PyNCMeshDataExtractor(PyDataExtractor):
    NON_RESULT_VARIABLES = [
        'restime',
        'cell_nvert',
        'cell_node',
        'nl',
        'idx2',
        'idx3',
        'cell_x',
        'cell_y',
        'cell_zb',
        'cell_a',
        'node_x',
        'node_y',
        'node_zb',
        'layerface_z',
        'stat'
    ]

    def __init__(self, fpath: str | Path, engine: str = None):
        self.long_name_to_variable = {}
        self.variables = []
        if (H5Engine.available() and engine is None) or (engine and engine.lower() == 'h5py'):
            self.engine = H5Engine(fpath)
        elif (NCEngine.available() and engine is None) or (engine and engine.lower() == 'netcdf4'):
            self.engine = NCEngine(fpath)
        else:
            raise ImportError('Unable to find a library for reading NCMesh files. Require NetCDF4 of h5py.')

    @contextlib.contextmanager
    def open(self) -> typing.Generator['PyNCMeshDataExtractor', None, None]:
        """Context manager for opening and closing the data extractor."""
        with self.engine.open():
            yield self.engine.hnd

    def open_reader(self):
        self.engine.open_reader()

    def close_reader(self):
        self.engine.close()

    def times(self, data_type: str) -> np.ndarray:
        if self.is_static(data_type):
            return np.array([])
        return self.engine.data('ResTime')

    def data_types(self) -> list[str]:
        dtypes = []
        for variable in self.engine.iterate():
            self.variables.append(variable)
            if variable.lower() not in self.NON_RESULT_VARIABLES:
                if variable.lower() == 'zb':  # special treatment for variable bed level result type - "bed elevation" is already for the static version
                    long_name = 'dynamic bed level'
                else:
                    long_name = self.engine.get_property(variable, 'long_name')
                if not isinstance(long_name, str) or not long_name.strip():
                    long_name = variable.lower().replace('_', ' ')
                elif variable.lower().endswith('_x'):
                    self.long_name_to_variable[long_name] = variable
                    long_name = long_name[2:]
                    variable = variable[:-2]
                elif variable.lower().endswith('_y'):
                    self.long_name_to_variable[long_name] = variable
                    continue
                self.long_name_to_variable[long_name] = variable
                dtypes.append(long_name)
        return dtypes

    def reference_time(self, data_type: str) -> datetime | None:
        units = self.engine.get_property('ResTime', 'units')
        if 'since' in units:
            ref_str = units.split('since')[1].strip()
            try:
                ref_time = _fromisoformat(ref_str)
            except ValueError:
                ref_time = datetime.strptime(ref_str, '%Y-%m-%d %H:%M:%S')
            if ref_time.tzinfo is None:
                ref_time = ref_time.replace(tzinfo=timezone.utc)
            return ref_time
        return None

    def is_vector(self, data_type: str) -> bool:
        test = f'{data_type}_x' if not data_type.endswith('_x') else data_type
        return test in self.engine

    def is_3d(self, data_type: str) -> bool:
        if 'numcells3d' in [x.lower() for x in self.engine.dimension_names(data_type)]:
            return True
        return False

    def is_static(self, data_type: str) -> bool:
        dims = self.engine.dimension_names(data_type)
        if 'time' not in [x.lower() for x in dims]:
            return True
        if self.engine.data_shape(data_type)[[x.lower() for x in dims].index('time')] == 1:
            return True
        return False

    def spherical(self) -> bool:
        if self.engine.ENGINE_NAME == 'NetCDF4':
            try:
                return self.engine.get_property('', 'spherical').lower() == 'true'
            except AttributeError:
                return False
        else:
            try:
                return self.engine.get_property('', 'spherical').lower() == 'true'
            except (AttributeError, KeyError):
                return False

    def data(self, data_type: str, index: PyDataExtractor.SliceType | PyDataExtractor.MultiSliceType) -> np.ndarray:
        return self.engine.data(data_type, index)

    def wd_flag(self, data_type: str, index: PyDataExtractor.SliceType | PyDataExtractor.MultiSliceType) -> np.ndarray:
        return self.engine.data('stat', index).astype(bool)

    def data_shape(self, data_type: str) -> tuple[int, ...]:
        return tuple(self.engine.data_shape(data_type))

    def wd_flag_shape(self, data_type: str) -> tuple[int, ...]:
        return tuple(self.engine.data_shape('stat'))

    def dimension_names(self, variable_name: str) -> tuple[str, ...]:
        return self.engine.dimension_names(variable_name)

    def on_vertex(self, data_type: str) -> bool:
        dims = set([x.lower() for x in self.dimension_names(data_type)])
        return len({'numcells2d', 'numcells3d'}.intersection(dims)) == 0
    
    def cell_count(self) -> int:
        return self.engine.data_shape('cell_X')[0]
    
    def node_count(self) -> int:
        return self.engine.data_shape('node_X')[0]

    def cell_index(self, cell_id: int | list[int] | np.ndarray, data_type: str) -> np.ndarray:
        return self.data('idx3', cell_id).flatten() - 1

    def zlevel_count(self, cell_idx2: int | np.ndarray | list[int]) -> int | np.ndarray | list[int]:
        return self.data('NL', cell_idx2).flatten()

    def zlevels(self, time_index: int, nlevels: int, cell_idx2: int | np.ndarray,
                cell_idx3: int | np.ndarray) -> np.ndarray:
        idx = cell_idx2 + cell_idx3
        if isinstance(cell_idx2, int):
            a = self.data('layerface_Z', (time_index, slice(idx, idx + nlevels + 1)))
        else:
            idx = [i + j for i, nlevel in np.column_stack((idx, nlevels)) for j in range(nlevel + 1)]
            a = self.data('layerface_Z', (time_index, idx))
        return a
