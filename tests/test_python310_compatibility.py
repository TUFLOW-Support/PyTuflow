"""Regression coverage for Python 3.10 production compatibility."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from pytuflow.project.template.engine import TemplateEngine
from pytuflow._tmf.inp.time_inp import TimeInputMixin
from pytuflow._outputs.pymesh.extractors.ncmesh_data_extractor import PyNCMeshDataExtractor


def test_template_relative_paths(tmp_path):
    out_path = tmp_path / 'runs' / 'model.tcf'
    source = tmp_path / 'inputs' / 'terrain.tif'
    values = {
        'grid': str(source),
        'other': str(tmp_path / 'inputs' / 'other.tif'),
        'escaped': str(source),
        'directive': str(source),
        'unused': str(source),
        'relative': 'already-relative.tif',
        'number': 12,
    }
    text = (
        'Read Grid Zpts == ${grid}\n'
        'Read GIS == $other\n'
        'Repeated == $grid\n'
        'Escaped == $$escaped\n'
        'Malformed == ${unused\n'
        '##IF $directive##\n'
        'Relative == $relative\n'
        'Number == $number\n'
        'Missing == $missing\n'
    )
    expected = values.copy()
    expected['grid'] = os.path.relpath(source, out_path.parent)
    expected['other'] = os.path.relpath(values['other'], out_path.parent)
    assert TemplateEngine.make_relative(text, out_path, values) == expected
    assert values['grid'] == str(source)
    assert TemplateEngine.make_relative(text, Path(), values) is values


def _time_command(value, time_format='ISODATE', iso_format=None):
    return SimpleNamespace(
        value=value,
        config=SimpleNamespace(time_format=time_format, ISODATE_FORMAT=iso_format),
    )


@pytest.mark.parametrize(('value', 'expected'), [
    ('2026-01-01T00:00:00Z', datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ('2026-01-01T00:00:00+00:00', datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ('2026-01-01T08:00:00+08:00', datetime(2026, 1, 1, 8, tzinfo=timezone(timedelta(hours=8)))),
    ('2026-01-01 00:00:00', datetime(2026, 1, 1)),
    ('2026-01-01', datetime(2026, 1, 1)),
])
def test_tcf_iso_time(value, expected):
    actual = TimeInputMixin()._parse_time(_time_command(value))
    assert actual == expected
    assert actual.tzinfo == expected.tzinfo


def test_tcf_existing_time_behaviour():
    mixin = TimeInputMixin()
    assert mixin._parse_time(_time_command('1.25', time_format='HOURS')) == 1.25
    assert mixin._parse_time(_time_command('01/02/2026', iso_format='%d/%m/%Y')) == datetime(2026, 2, 1)
    for invalid in ('not-a-date', '2026-01-01Z'):
        assert mixin._parse_time(_time_command(invalid)) == invalid


def _reference_time(units):
    extractor = PyNCMeshDataExtractor.__new__(PyNCMeshDataExtractor)
    extractor.engine = SimpleNamespace(get_property=lambda *args: units)
    return extractor.reference_time('water level')


@pytest.mark.parametrize(('units', 'expected'), [
    ('hours since 2026-01-01T00:00:00Z', datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ('hours since 2026-01-01T00:00:00+00:00', datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ('hours since 2026-01-01 08:00:00+08:00', datetime(2026, 1, 1, 8, tzinfo=timezone(timedelta(hours=8)))),
    ('hours since 2026-01-01 00:00:00', datetime(2026, 1, 1, tzinfo=timezone.utc)),
    ('hours', None),
])
def test_ncmesh_reference_time(units, expected):
    actual = _reference_time(units)
    assert actual == expected
    if expected is not None:
        assert actual.tzinfo == expected.tzinfo


def test_ncmesh_invalid_reference_time():
    with pytest.raises(ValueError):
        _reference_time('hours since not-a-date')
