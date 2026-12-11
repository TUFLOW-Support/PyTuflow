from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Generator, Union

try:
    import pandas as pd
except ImportError:
    from ..pymesh.stubs import pandas as pd

from ..._fm import ZZN


class FMResultDriver:
    """Flood Modeller Result Driver. This class helps decode/parse the different supported result files.

    This class can be initialised directly and the correct subclass will be returned based on the file extension
    and content.

    Parameters
    ----------
    fpath: Path
        File path to the Flood Modeller result file.
    """

    def __new__(cls, fpath: Path):
        if fpath.suffix.lower() == '.csv':
            csv_version = FMResultDriver.fm_csv_version(fpath)
            if csv_version == 'gui':
                cls = FMGuiCSVResult
            elif csv_version == 'python':
                cls = FMPythonCSVResult
        elif fpath.suffix.lower() == '.zzn':
            cls = FMZZNResult
        return object.__new__(cls)

    def __init__(self, fpath: Path):
        # private
        self._reference_time = None

        #: str: The driver name
        self.driver_name = ''

        #: str: Display name of the result file.
        self.display_name = ''

        #: Path: Path to the result file.
        self.fpath = fpath

        #: list[str]: IDs in the result file.
        self.ids = []

        #: pd.DataFrame: DataFrame containing the result data.
        self.df = None

        #: list[str]: Result types in the result file.
        self.result_types = []

        #: list[float]: Timesteps in the result file.
        self.timesteps = []

        self.load()

    @staticmethod
    def fm_csv_version(fpath: Path) -> str:
        """Determine the version of the Flood Modeller CSV file
        i.e. whether it was exported via the GUI or the python API.

        Parameters
        ----------
        fpath: Path
            Path to the Flood Modeller CSV file.

        Returns
        -------
        str
            'gui' if the file was exported via the GUI, 'python' if exported via the python API.
        """
        with fpath.open() as f:
            line1, line2, line3 = None, None, None
            for line in f:
                data = line.split(',')
                if len(data) > 2 and not data[0].strip() and data[1].strip() and data[1].strip() == data[2].strip():
                    return 'python'
                if line1 == '\n' and line2 and 'time' in line.strip().lower():
                    return 'gui'
                else:
                    line2 = None
                if line1 == '\n':
                    line2 = line
                else:
                    line1 = None
                if line == '\n':
                    line1 = '\n'
        raise ValueError(f'Unable to determine whether the Flood Modeller '
                         f'CSV file was written by python or from the GUI: {fpath}.')

    def load(self) -> None:
        """Loads the result file."""
        raise NotImplementedError

    @property
    def reference_time(self) -> Union[datetime, None]:
        #: datetime: reference time of the result file.
        return self._reference_time

    @reference_time.setter
    def reference_time(self, value: datetime) -> None:
        self._reference_time = value


class FMGuiCSVResult(FMResultDriver):
    """Flood Modeller GUI CSV result driver.

    Parameters
    ----------
    fpath: Path
        File path to the Flood Modeller result file.
    """

    def __init__(self, fpath: Path):
        #: str: Header of the CSV file.
        self.header = None
        super().__init__(fpath)
        self.driver_name = 'csv-gui'

    def __repr__(self) -> str:
        if isinstance(self.fpath, list):
            return f'<FM CSV GUI Export: {self.fpath[0].stem}>'
        return f'<FM CSV GUI Export>'

    @property
    def display_name(self) -> str:
        #: str: Display name of the result file.
        if self.header:
            _, fpath = [x.strip() for x in self.header.split('file', 1)]
            if os.name != 'nt' and '\\' in fpath:
                fpath = fpath.replace('\\', '/')
            return Path(fpath).stem
        if self.fpath:
            return self.fpath.stem
        return ''

    @display_name.setter
    def display_name(self, value: str) -> None:
        pass

    def load(self) -> None:
        # docstring inherited
        self.header = self.get_header()
        for res_type, ind, nrows in self.find_results():
            self.result_types.append(res_type)
            df = pd.read_csv(self.fpath, skiprows=ind, nrows=nrows)
            df = df.set_index('Time (hr)')
            if not self.ids:
                # noinspection PyUnresolvedReferences
                self.ids = df.columns.tolist()
            df.columns = [f'{res_type}::{x}' for x in df.columns]
            if self.df is None:
                self.df = df
            else:
                self.df = pd.concat([self.df, df], axis=1)

    def get_header(self) -> str | None:
        """Get the header of the CSV file. The GUI CSV may not always be exported with the header.

        Returns
        -------
        str
            Header of the CSV file.
        """
        with self.fpath.open() as f:
            line = f.readline()
            if 'Output data from file' in line:
                return line.strip()
        return None


    def find_results(self) -> Generator[tuple[str, int, int], None, None]:
        """Find the start of the next result type in the file.

        Yields
        ------
        tuple[str, int, int]
            Result type, start index, number of rows.
        """
        with self.fpath.open() as f:
            start, nrows, type_, next_  = None, None, None, False
            for i, line in enumerate(f):
                if not line.strip():
                    next_ = True
                elif next_:
                    type_ = line.strip()
                    next_ = False
                elif type_ and not start:
                    start = i

                if next_ and start:
                    yield type_, start, i - start - 1
                    start, type_ = None, None


class FMPythonCSVResult(FMResultDriver):
    """Flood Modeller Python API CSV result driver.

    Parameters
    ----------
    fpath: Path
        File path to the Flood Modeller result file.
    """

    def __init__(self, fpath: Path):
        super().__init__(fpath)
        self.driver_name = 'csv-python'

    def __repr__(self) -> str:
        if isinstance(self.fpath, list):
            return f'<FM CSV Python Export: {self.fpath[0].stem}>'
        return f'<FM CSV Python Export>'

    def load(self) -> None:
        # docstring inherited
        self.df = pd.read_csv(self.fpath, header=[0, 1, 2])
        self.df.columns = self.df.columns.map(lambda x: '::'.join([y for y in x if 'Unnamed' not in y]))
        self.df = self.df.set_index('Time (hr)')
        for col_name in self.df.columns:
            type_, id_ = col_name.split('::', 1)
            if type_.strip() not in self.result_types:
                self.result_types.append(type_.strip())
            if id_.strip() not in self.ids:
                self.ids.append(id_.strip())
        self.timesteps = self.df.index.tolist()
        self.display_name = self.fpath.stem


class FMZZNResult(FMResultDriver):
    """Flood Modeller ZZN result driver.

    Parameters
    ----------
    fpath: Path
        File path to the Flood Modeller result file.
    """

    def __init__(self, fpath: Path):
        #: ZZN: ZZN object.
        self.zzn = None
        super().__init__(fpath)
        self.driver_name = 'zzn'

    def __repr__(self) -> str:
        if isinstance(self.fpath, list):
            return f'<FM ZZN: {self.fpath[0].stem}>'
        return f'<FM ZZN>'

    def load(self) -> None:
        # docstring inherited
        self.zzn = ZZN(self.fpath)
        self.ids = self.zzn.labels()
        self.timesteps = self.zzn.timesteps()
        self.result_types = ['Flow', 'Stage', 'Froude', 'Velocity', 'Mode',  'State']
        for res_type in self.result_types:
            df = pd.DataFrame(self.zzn.get_time_series_data(res_type))
            df.columns = [f'{res_type}::{x}' for x in self.ids]
            df['Time (hr)'] = self.timesteps
            df = df.set_index('Time (hr)')
            if self.df is None:
                self.df = df
            else:
                self.df = pd.concat([self.df, df], axis=1)
        self.display_name = self.fpath.stem
        self._reference_time = self.zzn.reference_time()

    @property
    def reference_time(self) -> Union[datetime, None]:
        return self._reference_time

    @reference_time.setter
    def reference_time(self, value: datetime) -> None:
        pass
