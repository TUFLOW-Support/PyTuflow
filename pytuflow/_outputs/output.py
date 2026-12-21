from __future__ import annotations

import json
import re
import typing
from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote, unquote
from typing import ClassVar, Union

import numpy as np
try:
    import pandas as pd
except ImportError:
    from .pymesh.stubs import pandas as pd

from .._pytuflow_types import PathLike, TimeLike, PlotExtractionLocation


with (Path(__file__).parent / 'data' / 'data_type_name_alternatives.json').open() as f:
    DATA_TYPE_NAME_ALTERNATIVES = json.load(f)

DEFAULT_REFERENCE_TIME = datetime(1990, 1, 1, tzinfo=timezone.utc)


class Output(ABC):
    """Base class for all TUFLOW output classes. This class should not be initialised directly."""

    DOMAIN_TYPES: ClassVar[dict] = {}
    GEOMETRY_TYPES: ClassVar[dict] = {}
    ATTRIBUTE_TYPES: ClassVar[dict] = {}
    ID_COLUMNS: ClassVar[list] = []

    @abstractmethod
    def __init__(self, *fpath: PathLike, **kwargs) -> None:
        super().__init__()
        self.fpath = fpath
        self._loaded = False

        #: str: The result name
        self.name = ''
        #: bool: Does the result have an inherent reference time. The :attr:`reference_time` property will return a value regardless of whether the result actually has a explicit reference time.
        self.has_reference_time = False
        #: datetime: The reference time for the output
        self.reference_time = datetime(1990, 1, 1, tzinfo=timezone.utc)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__} ({self.name})"

    @staticmethod
    def _looks_like_this(*fpath: PathLike) -> bool:
        """Check if the given file(s) look like this output type.

        Parameters
        ----------
        fpath : PathLike
            The path to the output file(s).

        Returns
        -------
        bool
            True if the file(s) look like this output type.
        """
        return True

    @staticmethod
    def _looks_empty(*fpath: PathLike, **kwargs) -> bool:
        """Check if the given file(s) look empty or incomplete.

        Parameters
        ----------
        fpath : PathLike
            The path to the output file(s).

        Returns
        -------
        bool
            True if the file(s) look empty.
        """
        return False

    def times(self, filter_by: str = None, fmt: str = 'relative') -> list[TimeLike]:
        """Returns all the available times for the given context.

       The context is an optional input that can be used to filter the return further. E.g. this can be used to
       get the times only for a given 1D channel.

       Parameters
       ----------
       filter_by : str, optional
           The context to filter the times by.
       fmt : str, optional
           The format for the times. Options are 'relative' or 'absolute'.

       Returns
       -------
       list[TimeLike]
           The available times in the requested format.
       """
        def generate_times(row):
            if isinstance(row['dt'], tuple):
                return np.array(row['dt']) / 3600.
            else:
                if np.isclose(row['start'], row['end'], rtol=0., atol=0.001).all():
                    return np.array([])
                a = np.arange(row['start'], row['end'], row['dt'] / 3600.)
                if not np.isclose(a[-1], row['end'], rtol=0., atol=0.001):
                    a = np.append(a, np.reshape(row['end'], (1,)), axis=0)
                return a[a <= row['end']]

        # generate a DataFrame with all a combination of result types that meet the context
        ctx, _ = self._filter(filter_by)
        if ctx.empty:
            return []
        if not np.intersect1d(['start', 'end', 'dt'], ctx.columns).all():
            return []

        # generate a lit of times based on the unique start, end and dt values
        time_prop = ctx[['start', 'end', 'dt']].drop_duplicates()
        time_prop['times'] = time_prop.apply(generate_times, axis=1)
        combined_times = pd.Series([time for times_list in time_prop['times'] for time in times_list])
        unique_sorted_times = pd.Series(combined_times.unique()).sort_values().reset_index(drop=True)

        if fmt == 'absolute':
            return [self.reference_time + timedelta(hours=x) for x in unique_sorted_times.tolist()]
        return unique_sorted_times.tolist()

    def data_types(self, filter_by: str = None) -> list[str]:
        """Returns all the available data types (result types) for the output given the context.

        The ``filter_by`` is an optional input that can be used to filter the return further. E.g. this can be used to
        return only data types that contain maximum results.

        Parameters
        ----------
        filter_by : str, optional
            The context to filter the data types by.

        Returns
        -------
        list[str]
            The available data types.
        """
        ctx, _ = self._filter(filter_by)
        if ctx.empty:
            return []

        return ctx['data_type'].unique().tolist()

    @abstractmethod
    def time_series(self, locations: PlotExtractionLocation, data_types: str | list[str] | None,
                    time_fmt: str = 'relative', **kwargs) -> pd.DataFrame:
        """Returns a time series dataframe for the given location and data type. The return DataFrame may have multiple
        time columns if the output time series data do not share a common time key.

        Parameters
        ----------
        locations : PlotExtractionLocation
            The location to extract the time series data for.
        data_types : str | list[str]
            The data type to extract the time series data for.
        time_fmt : str, optional
            The format for the time column. Options are 'relative' or 'absolute'.

        Returns
        -------
        pd.DataFrame
            The time series data.
        """
        pass

    @abstractmethod
    def section(self, locations: PlotExtractionLocation, data_types: Union[str, list[str]],
                time: TimeLike, **kwargs) -> pd.DataFrame:
        """Returns a section dataframe for the given location and data type.

        Parameters
        ----------
        locations : PlotExtractionLocation
            The location to extract the section data for.
        data_types : str | list[str]
            The data type to extract the section data for.
        time : TimeLike
            The time to extract the section data for.

        Returns
        -------
        pd.DataFrame
            The section data.
        """
        pass

    @abstractmethod
    def curtain(self, locations: PlotExtractionLocation, data_types: Union[str, list[str]],
                time: TimeLike) -> pd.DataFrame:
        """Returns a dataframe containing curtain plot data for the given location and data type.

        Parameters
        ----------
        locations : PlotExtractionLocation
            The location to extract the curtain data for.
        data_types : str | list[str]
            The data type to extract the curtain data for.
        time : TimeLike
            The time to extract the curtain data for.

        Returns
        -------
        pd.DataFrame
            The curtain data.
        """
        pass

    @abstractmethod
    def profile(self, locations: PlotExtractionLocation, data_types: Union[str, list[str]],
                time: TimeLike, **kwargs) -> pd.DataFrame:
        """Returns a dataframe containing vertical profile data for the given location and data type.

        Parameters
        ----------
        locations : PlotExtractionLocation
            The location to extract the profile data for.
        data_types : str | list[str]
            The data type to extract the profile data for.
        time : TimeLike
            The time to extract the profile data for.

        Returns
        -------
        pd.DataFrame
            The profile data.
        """
        pass

    def _overview_dataframe(self) -> pd.DataFrame:
        pass

    def _filter(self, filter_by: str, filtered_something: bool = False, df: pd.DataFrame = None,
                ignore_excess_filters: bool = False) -> tuple[pd.DataFrame, dict[str, bool]]:
        """Returns a DataFrame with the output combinations for the given filter string and a dictionary
        of what filters were triggered by the filter_by string.

        Parameters
        ----------
        filter_by : str
            The context to extract the combinations for.
        filtered_something : bool, optional
            Sets the filtered_something flag to True immediately. This allows the method to be overridden in subclasses,
            and to call the super() method with some filtering already applied.
        df : pd.DataFrame, optional
            Sets the DataFrame to filter. If not provided, it will use the overview DataFrame. This allows the method to
            be overridden in subclasses and to call the super() method with some filtering already applied.
        ignore_excess_filters : bool, optional
            If True, the method will ignore any filters that do not match any of the available contexts. Otherwise,
            leftover filters will result in an empty DataFrame.

        Returns
        -------
        tuple[pd.DataFrame, dict[str, bool]]
            The context combinations and a dictionary of what filters were triggered.
        """
        domain_filter = False
        geom_filter = False
        attr_filter = False
        dtype_filter = False
        id_filter = False

        filter_by, ids = self._parse_filter_by(filter_by)
        df = self._overview_dataframe() if df is None else df
        if not filter_by and not ids:
            return df, {'domain': False, 'geometry': False, 'attribute': False, 'data_type': False, 'id': False}

        # domain
        if self.DOMAIN_TYPES:
            df, domain_filter = self._filter_generic(filter_by, df, self.DOMAIN_TYPES, 'domain')

        # geometry
        if self.GEOMETRY_TYPES:
            df, geom_filter = self._filter_generic(filter_by, df, self.GEOMETRY_TYPES, 'geometry')

        # attribute types
        if self.ATTRIBUTE_TYPES:
            df, attr_filter = self._filter_generic(filter_by, df, self.ATTRIBUTE_TYPES, 'type')
            if not attr_filter and any([x for x in filter_by if x.lower() in [x.lower() for x in self.ATTRIBUTE_TYPES]]):
                df = pd.DataFrame(columns=df.columns)

        # data types
        df, dtype_filter = self._filter_by_data_type(filter_by, df)

        # ids
        if ids is None:
            df, id_filter = self._filter_by_id(self.ID_COLUMNS, filter_by, df)
        else:
            df, id_filter = self._filter_by_id(self.ID_COLUMNS, ids, df)
            filter_by = filter_by + ids

        filtered_something = filtered_something or domain_filter or geom_filter or attr_filter or dtype_filter or id_filter
        filtered = {
            'domain': domain_filter,
            'geometry': geom_filter,
            'attribute': attr_filter,
            'data_type': dtype_filter,
            'id': id_filter
        }

        has_results = not df.empty
        applied_filters = filtered_something
        excess_filters = bool(filter_by) and not ignore_excess_filters
        if not (has_results and applied_filters and not excess_filters):
            df = pd.DataFrame(columns=df.columns)

        return df, filtered

    @staticmethod
    def _parse_filter_by(filter_by: str | None) -> tuple[list[str], list[str] | None]:
        """no-doc

        Splits a filter string into ``(filter tokens, ids)``. The filter string is either the legacy format
        ``'<token>/<token>'`` (ids is None, and ids are matched from the tokens) or a URI style string such as
        ``'ids=<id1>/<id2>&resulttype=<type1>/<type2>&filter=<token>'``. Values are url-quoted so that ids can contain
        reserved characters. In URI style, ``resulttype`` and ``filter`` tokens are never matched against ids, and
        ``ids`` are never matched against the result types or other filters.
        """
        if not filter_by:
            return [], None
        if not re.match(r'^(?:ids|resulttype|filter)=', filter_by, re.IGNORECASE):
            return [x.strip().lower() for x in filter_by.split('/') if x], None
        tokens, ids = [], []
        for part in filter_by.split('&'):
            key, _, value = part.partition('=')
            values = [unquote(x).strip().lower() for x in value.split('/') if x]
            if key.strip().lower() == 'ids':
                ids.extend(values)
            else:
                tokens.extend(values)
        return tokens, ids

    @staticmethod
    def _build_filter_by(filter_tokens: list[str] | None = None, ids: list[str] | None = None,
                         data_types: list[str] | None = None) -> str:
        """no-doc

        Builds a URI style filter string. See :meth:`_parse_filter_by`.
        """
        parts = []
        for key, values in (('ids', ids), ('resulttype', data_types), ('filter', filter_tokens)):
            if values:
                parts.append(f'{key}=' + '/'.join(quote(x, safe='') for x in values))
        return '&'.join(parts) if parts else 'ids='

    @classmethod
    def _map_filter_tokens(cls, filter_by: str | None, func) -> str | None:
        """no-doc

        Applies a str -> str function (e.g. alias replacement) to the filter tokens only (never the ids) and returns
        the filter string in its original style.
        """
        tokens, ids = cls._parse_filter_by(filter_by)
        if ids is None:
            return func(filter_by)
        tokens = [x for x in func('/'.join(tokens)).split('/') if x]
        return cls._build_filter_by(tokens, ids)

    @staticmethod
    def _get_standard_data_type_name(name: str) -> str:
        """no-doc

        Returns the standard data type name for a given name. The name can be a short name, long name, or
        any standard alternate name of the given data type.
        """
        for key, vals in DATA_TYPE_NAME_ALTERNATIVES['data_types'].items():
            if name.lower() == key.lower():
                return key
            for val in vals:
                if re.match(fr'^(?:(?:t?(?:max|min)(?:imums?/?)?|time[\s_-]+of[\s_-]+peak)(?:\s|_|-)?)?{val}(?:(?:\s|_|-)?/?t?(?:max|min)(?:imums?)?)?$', name,
                            re.IGNORECASE):
                    if '\\d' in key:
                        n = re.findall(r'\d+', name)
                        return key.replace('\\d', n[0]) if n else key
                    return key

        return name.lower()

    def _load(self):
        pass

    @staticmethod
    def _parse_time_units_string(string: str, regex: str, fmt: list[str] | str) -> tuple[datetime, str]:
        """Parses a string containing the time units and reference time
        e.g. hours since 1990-01-01 00:00:00
        Returns the reference time as a datetime object, the time units as a single character.

        Parameters
        ----------
        string : str
           String containing the time units and reference time.
        regex : str
            Regular expression to match the format of the reference time.
        fmt : str
            Format of the reference time.

        Returns
        -------
        tuple[datetime, str]
            Reference time and time units.
        """
        if 'hour' in string:
            u = 'h'
        elif 'minute' in string:
            u = 'm'
        elif 'second' in string:
            u = 's'
        elif 'since' in string:
            u = string.split(' ')[0]
        else:
            u = string
        time = re.findall(regex, string)
        if time:
            if isinstance(fmt, str):
                fmt = [fmt]
            for f in fmt:
                try:
                    dt = datetime.strptime(time[0], f)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt, u
                except ValueError:
                    pass
        return DEFAULT_REFERENCE_TIME, u

    @staticmethod
    def _closest_time_index(
            timesteps: list[TimeLike],
            time: TimeLike,
            method: str = 'previous',
            tol: float = 0.001
    ) -> int:
        """Returns the index of the closest time in the provided timesteps.
        It will try and find any matching time within the given tolerance, otherwise will return the index of the
        previous or next time depending on the method.
        """
        if isinstance(time, datetime):
            if time.tzinfo is None:
                time = time.replace(tzinfo=timezone.utc)
            a = np.array([(x - time).total_seconds() for x in timesteps])
        else:
            a = np.array([x - time for x in timesteps])

        isclose = np.isclose(a, 0, rtol=0., atol=tol)
        if isclose.any():
            return int(np.argwhere(isclose).flatten()[0])

        if method == 'previous':
            prev = a > 0
            if prev.any():
                return np.flatnonzero(prev)[0]
            else:
                return len(timesteps) - 1
        elif method == 'next':
            next_ = a < 0
            if next_.any():
                return np.flatnonzero(next_)[-1]
            else:
                return 0
        elif method == 'closest':
            return int(np.abs(a).argmin())

        return 0

    @staticmethod
    def _filter_generic(ctx: list[str],
                   df: pd.DataFrame,
                   possible_types: dict[typing.Any, list[str]],
                   column_name: str,
                   exclude: bool = False) -> tuple[pd.DataFrame, bool]:
        # NOTE: `ctx` is mutated in-place. Matched tokens are removed so that
        # the caller can detect unconsumed (excess) tokens after all filters
        # have been applied. Callers must not rely on `ctx` being unchanged
        # after this call.
        def remove_from_ctx(ctx1, types):
            for typ1 in types:
                while typ1 in ctx1:
                    ctx1.remove(typ1)

        filtered_something = False
        ctx_ = []
        for typ, aliases in possible_types.items():
            if np.intersect1d(ctx, aliases).size:
                filtered_something = True
                ctx_.append(typ)
                remove_from_ctx(ctx, aliases)

        if filtered_something:
            if ctx_ and isinstance(ctx_[0], str):
                df = df[df[column_name].str.lower().isin(ctx_)] if not exclude else df[~df[column_name].str.lower().isin(ctx_)]
            elif column_name in df.columns:
                df = df[df[column_name].isin(ctx_)] if not exclude else df[~df[column_name].isin(ctx_)]
            else:
                df = pd.DataFrame(columns=df.columns)

        return df, filtered_something

    def _filter_by_data_type(self, ctx: list[str], df: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
        filtered_something = False
        if 'data_type' not in df.columns:
            return df, filtered_something
        for i in range(len(ctx)):
            max_ = 'max' in ctx[i].lower()
            ctx[i] = self._get_standard_data_type_name(ctx[i])
            if max_:
                ctx[i] = f'max {ctx[i]}'
        ctx_dict = {x: [x] for x in ctx if x in df['data_type'].unique()}
        if ctx_dict:
            df, filtered_something = self._filter_generic(ctx, df, ctx_dict, 'data_type')
        return df, filtered_something

    @staticmethod
    def _filter_by_id(id_cols: list[str], ctx: list[str], df: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
        filtered_something = False
        if not ctx or df.empty:
            return df, filtered_something

        df1 = pd.DataFrame()
        for id_ in id_cols:
            df2 = df[df[id_].str.lower().isin(ctx)]
            if not df2.empty:
                filtered_something = True
                df1 = pd.concat([df1, df2], axis=0) if not df1.empty else df2
            if not df.empty:
                j = len(ctx) - 1
                for i, x in enumerate(reversed(ctx.copy())):
                    if df[id_].str.lower().isin([x.lower()]).any():
                        ctx.pop(j - i)

        df = df1 if not df1.empty else df
        return df, filtered_something
