"""Tests for :mod:`pytuflow.arr.temporal_patterns`, using cached real Data Hub zip
downloads (``tests/arr/fixtures/point_tp.zip``/``areal_tp.zip``) rather than live
network access.
"""

from __future__ import annotations

import pytest

from pytuflow.arr.temporal_patterns import (
    TemporalPatternSet,
    aep_band,
    nearest_areal_tp_area,
    parse_areal_tp_csv,
    parse_point_tp_csv,
)


@pytest.mark.parametrize('aep_name, expected', [
    ('0.5EY', 'frequent'),
    ('20%', 'frequent'),
    ('50%', 'frequent'),
    ('14.4%', 'intermediate'),
    ('10%', 'intermediate'),
    ('3.2%', 'rare'),
    ('1%', 'rare'),
    ('0.5%', 'rare'),
    ('1 in 200', 'rare'),
    ('1 in 2000', 'rare'),
])
def test_aep_band(aep_name, expected):
    assert aep_band(aep_name) == expected


def test_aep_band_very_rare_warns(caplog):
    import logging
    with caplog.at_level(logging.INFO):
        band = aep_band('1 in 5000')
    assert band == 'rare'
    assert 'Very Rare' in caplog.text


@pytest.mark.parametrize('area, expected', [
    (10, None), (50, None), (75, 100), (150, 200), (500, 500), (600, 1000),
    (40000, 40000), (100000, 40000),
])
def test_nearest_areal_tp_area(area, expected):
    assert nearest_areal_tp_area(area) == expected


def test_nearest_areal_tp_area_below_minimum_is_none():
    assert nearest_areal_tp_area(50) is None


def test_parse_point_tp_csv(point_tp_csv):
    df = parse_point_tp_csv(point_tp_csv)
    assert set(df.columns) >= {'event_id', 'duration', 'timestep', 'region', 'aep_band', 'tp_number', 'increments'}
    assert len(df) > 0
    # every group of (duration, aep_band) should have exactly 10 realizations, numbered 1-10
    counts = df.groupby(['duration', 'aep_band'])['tp_number'].apply(list)
    for tp_numbers in counts:
        assert sorted(tp_numbers) == list(range(1, 11))
    # increments for a pattern should sum to ~100%
    for incr in df['increments'].head(20):
        assert sum(incr) == pytest.approx(100.0, abs=0.5)


def test_parse_areal_tp_csv(areal_tp_csv):
    df = parse_areal_tp_csv(areal_tp_csv)
    assert set(df.columns) >= {'event_id', 'duration', 'timestep', 'region', 'area', 'tp_number', 'increments'}
    assert len(df) > 0
    assert set(df['area'].unique()) <= {100, 200, 500, 1000, 2500, 5000, 10000, 20000, 40000}
    for incr in df['increments'].head(20):
        assert sum(incr) == pytest.approx(100.0, abs=0.5)


def test_temporal_pattern_set_areal_preferred_within_area(point_tp_csv, areal_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=150)
    assert tps.tp_area == 200
    patterns = tps.patterns(720, '1%')
    assert len(patterns) == 10
    assert patterns[0].source == 'areal'


def test_temporal_pattern_set_falls_back_to_point_below_areal_min_duration(point_tp_csv, areal_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=150)
    short_duration = int(point_df['duration'].min())
    patterns = tps.patterns(short_duration, '50%')
    assert all(p.source == 'point' for p in patterns)


def test_temporal_pattern_set_no_areal_data_uses_point_only(point_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    tps = TemporalPatternSet(point_df, areal_tp=None, catchment_area=150)
    patterns = tps.patterns(720, '1%')
    assert all(p.source == 'point' for p in patterns)


def test_temporal_pattern_set_no_catchment_area_uses_point_only(point_tp_csv, areal_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=None)
    patterns = tps.patterns(720, '1%')
    assert all(p.source == 'point' for p in patterns)


def test_all_point_tp_includes_other_bands(point_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    tps = TemporalPatternSet(point_df, areal_tp=None, catchment_area=150)
    duration = int(point_df['duration'].min())
    default_patterns = tps.patterns(duration, '50%')  # 'frequent' band
    assert len(default_patterns) == 10
    all_patterns = tps.patterns(duration, '50%', all_point_tp=True)
    assert len(all_patterns) == 30
    assert {p.band for p in all_patterns} == {'frequent', 'intermediate', 'rare'}
    # own band's patterns should come first, unaffected by the feature
    assert [p.tp_number for p in all_patterns[:10]] == [p.tp_number for p in default_patterns]


def test_add_areal_tp_adds_next_closest_area_buckets(point_tp_csv, areal_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=150)
    assert tps.tp_area == 200
    default_patterns = tps.patterns(720, '1%')
    assert len(default_patterns) == 10
    patterns = tps.patterns(720, '1%', add_areal_tp=1)
    assert len(patterns) == 20
    assert {p.group for p in patterns} == {0, 100}
    added = [p for p in patterns if p.group == 100]
    assert len(added) == 10
    # the added set should come from the next closest (500km2) area bucket, not the
    # catchment's own (200km2) bucket
    assert added != default_patterns


def test_add_areal_tp_two_sets(point_tp_csv, areal_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=150)
    patterns = tps.patterns(720, '1%', add_areal_tp=2)
    assert len(patterns) == 30
    assert sorted({p.group for p in patterns}) == [0, 100, 500]


def test_add_areal_tp_limits_when_out_of_area_buckets(point_tp_csv, areal_tp_csv, caplog):
    import logging
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    # catchment area maps to the largest (40,000km2) bucket - there is no larger bucket
    # to borrow additional patterns from.
    tps = TemporalPatternSet(point_df, areal_df, catchment_area=150)
    with caplog.at_level(logging.WARNING):
        patterns = tps.patterns(720, '1%', add_areal_tp=9)
    assert len(patterns) == 90
    assert 'Limiting number of additional areal temporal patterns' in caplog.text


def test_fetch_additional_region_point_tp_unknown_region_raises():
    from pytuflow.arr.exceptions import ArrError
    from pytuflow.arr.temporal_patterns import fetch_additional_region_point_tp
    with pytest.raises(ArrError, match='Unrecognised additional temporal pattern region'):
        fetch_additional_region_point_tp('nowhere')


def test_add_region_patterns_merges_into_point_tp(point_tp_csv):
    point_df = parse_point_tp_csv(point_tp_csv)
    tps = TemporalPatternSet(point_df, areal_tp=None, catchment_area=150)
    duration = int(point_df['duration'].min())
    default_patterns = tps.patterns(duration, '50%')
    assert len(default_patterns) == 10
    other_region_df = point_df[point_df['duration'] == duration].copy()
    other_region_df['region'] = 'Wet Tropics'
    tps.add_region_patterns(other_region_df)
    combined_patterns = tps.patterns(duration, '50%')
    assert len(combined_patterns) == 20
    regions = {p.region for p in combined_patterns}
    assert 'Wet Tropics' in regions


def test_add_region_patterns_merges_into_areal_tp(point_tp_csv, areal_tp_csv):
    # additional_tp should also take effect for areal-sourced durations (previously it
    # had no effect at all in that case, since only point patterns were ever merged).
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tp_area = nearest_areal_tp_area(150)
    tps = TemporalPatternSet(point_df, areal_tp=areal_df, catchment_area=150)
    duration = int(areal_df[areal_df['area'] == tp_area]['duration'].min())
    default_patterns = tps.patterns(duration, '50%')
    assert default_patterns
    assert all(p.source == 'areal' for p in default_patterns)
    native_count = len(default_patterns)
    native_regions = {p.region for p in default_patterns}

    other_region_areal_df = areal_df[
        (areal_df['area'] == tp_area) & (areal_df['duration'] == duration)
    ].copy()
    other_region_areal_df['region'] = 'Wet Tropics'
    other_region_point_df = point_df[point_df['duration'] == duration].copy()
    other_region_point_df['region'] = 'Wet Tropics'
    tps.add_region_patterns(other_region_point_df, other_region_areal_df)

    combined_patterns = tps.patterns(duration, '50%')
    assert all(p.source == 'areal' for p in combined_patterns)
    assert len(combined_patterns) == native_count + len(other_region_areal_df)
    regions = {p.region for p in combined_patterns}
    assert 'Wet Tropics' in regions
    assert native_regions <= regions
    # native region patterns are listed first
    assert combined_patterns[0].region in native_regions


def test_add_region_patterns_areal_none_does_not_affect_areal_tp(point_tp_csv, areal_tp_csv):
    # a region_areal_tp of None (e.g. a local CSV file additional_tp entry, which only
    # ever supplies point patterns) must leave the existing areal_tp table untouched.
    point_df = parse_point_tp_csv(point_tp_csv)
    areal_df = parse_areal_tp_csv(areal_tp_csv)
    tps = TemporalPatternSet(point_df, areal_tp=areal_df, catchment_area=150)
    before = tps.areal_tp.copy()
    other_region_df = point_df[point_df['duration'] == int(point_df['duration'].min())].copy()
    other_region_df['region'] = 'Wet Tropics'
    tps.add_region_patterns(other_region_df, None)
    assert tps.areal_tp.equals(before)


def test_temporal_pattern_set_from_files(tmp_path, point_tp_csv, areal_tp_csv):
    point_path = tmp_path / 'point.csv'
    with point_path.open('w', encoding='utf-8', newline='') as f:
        f.write(point_tp_csv)
    areal_path = tmp_path / 'areal.csv'
    with areal_path.open('w', encoding='utf-8', newline='') as f:
        f.write(areal_tp_csv)

    tps = TemporalPatternSet.from_files(str(point_path), str(areal_path), catchment_area=150)
    assert not tps.point_tp.empty
    assert tps.areal_tp is not None and not tps.areal_tp.empty
    assert tps.point_tp_csv == point_tp_csv.replace('\r\n', '\n')
    assert tps.areal_tp_csv == areal_tp_csv.replace('\r\n', '\n')


def test_temporal_pattern_set_from_files_point_only(tmp_path, point_tp_csv):
    point_path = tmp_path / 'point.csv'
    with point_path.open('w', encoding='utf-8', newline='') as f:
        f.write(point_tp_csv)
    tps = TemporalPatternSet.from_files(str(point_path), catchment_area=150)
    assert not tps.point_tp.empty
    assert tps.areal_tp is None


def test_temporal_pattern_set_from_files_missing_point_raises():
    from pytuflow.arr.exceptions import ArrError
    with pytest.raises(ArrError, match='point_tp_csv file not found'):
        TemporalPatternSet.from_files('/no/such/file.csv')


def test_load_additional_region_point_tp_csv(tmp_path, point_tp_csv):
    from pytuflow.arr.temporal_patterns import load_additional_region_point_tp_csv
    path = tmp_path / 'previous_PointTP_Increments.csv'
    with path.open('w', encoding='utf-8', newline='') as f:
        f.write(point_tp_csv)
    result = load_additional_region_point_tp_csv(str(path))
    assert result.raw_response is None
    assert result.csv_text == point_tp_csv.replace('\r\n', '\n')
    assert not result.dataframe.empty
    assert result.region == result.dataframe['region'].iloc[0]


def test_load_additional_region_point_tp_csv_missing_file_raises():
    from pytuflow.arr.exceptions import ArrError
    from pytuflow.arr.temporal_patterns import load_additional_region_point_tp_csv
    with pytest.raises(ArrError, match='not found'):
        load_additional_region_point_tp_csv('/no/such/file.csv')
