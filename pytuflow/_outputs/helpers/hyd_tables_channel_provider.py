from __future__ import annotations

import io
import re
from typing import TextIO

import numpy as np
try:
    import pandas as pd
except ImportError:
    from ..pymesh.stubs import pandas as pd


class HydTablesChannelProvider:
    """Provider class for reading and storing channel data from a TUFLOW 1d_ta_tables check file."""

    def __init__(self):
        #: bool: Whether the provider is finished reading
        self.finished = False
        #: dict: The database of channels
        self.database = {}
        self._stnd_col_names = []

    def read_next(self, fo: TextIO):
        """Read the next channel from the open file object. Check the :code:`finished` attribute to see if the provider
        has finished reading.

        Parameters
        ----------
        fo : TextIO
            Open file object to read the channel from.
        """
        buffer = io.StringIO()
        while True:
            line = fo.readline()
            if re.findall(r'^Channel', line):
                info = re.split(r'[\[\] ]', line)
                channel_id = info[1].strip()
                while True:
                    line_ = fo.readline()
                    if line_ == '\n' or not line_ or [x for x in line_.split(',') if x][0] == '\n':
                        break
                    a = line_.split(',')
                    try:
                        float(a[0])
                    except ValueError:
                        if a[0] != '"Bed"' and a[0] != '' and a[0] != '""' and a[0] != '"Inactive"':
                            a[-1] = a[-1].strip()
                            a.append('"Message"\n')
                            line_ = ','.join(a)
                    buffer.write(line_)
                buffer.seek(0)
                self.add_channel_entry(buffer, channel_id)
                return
            elif not line:
                self.finished = True
                return

    def add_channel_entry(self, fo: TextIO, channel_id: str):
        """Add a channel entry to the database.

        Parameters
        ----------
        fo : TextIO
            Open file object containing the channel data.
        channel_id : str
            The channel ID.
        """
        from ..output import Output
        df = pd.read_csv(fo, encoding_errors='ignore')
        if not self._stnd_col_names:
            self._stnd_col_names = [Output._get_standard_data_type_name(x) for x in df.columns]
        df.columns = self._stnd_col_names
        df = df.drop(df.columns[df.columns.str.contains('unnamed', regex=False)], axis=1)
        if df.message.dtype == np.float64:
            df.message = df.message.astype(str)
            df.message = ''
        df = df.set_index('elevation')
        df.columns = df.columns.str.split('(', n=1).str[0]
        self.database[channel_id] = df
