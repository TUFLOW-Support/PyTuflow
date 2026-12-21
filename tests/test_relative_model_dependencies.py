"""Relative TCF paths must preserve the complete deferred dependency inventory."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import pytest

from pytuflow import TCF, ValidationOptions, validate_batch_inputs
from pytuflow._tmf.deferred_dependency_fallback import collect_fallback_dependencies
from pytuflow._tmf.file_reference import make_file_reference
from pytuflow._tmf.parsers.command import Command
from pytuflow._tmf.settings import TCFConfig
from pytuflow._tmf.tfpathlib import TuflowPath


def _without_uuids(value):
    """Compare independently parsed models, retaining order and all provenance."""
    if isinstance(value, dict):
        return {key: _without_uuids(item) for key, item in value.items()
                if key != "input_uuid"}
    if isinstance(value, (list, tuple)):
        return tuple(_without_uuids(item) for item in value)
    return value


def _runs(result):
    return tuple(_without_uuids(asdict(run)) for run in result.runs)


def _report(result):
    return (_runs(result.dependencies), _without_uuids(asdict(result.validation)))


def _model(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    for directory in ("runs", "model/deep", "rain", "bc", "data"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    top = root / "runs/model.tcf"
    top.write_text(
        "Geometry Control File == ../model/geometry_<<~s1~>>.tgc\n"
        "Rainfall Control File == ../rain/rain.trfc\n"
        "BC Database == ../bc/boundaries.csv\n"
        "Read GIS BC == ../bc/boundaries.gpkg >> 2d_bc_lines\n"
        "Log Folder == log\n",
        encoding="utf-8",
    )
    for name in ("EXG", "DEV"):
        (root / f"model/geometry_{name}.tgc").write_text(
            "Read File == inline.trd\n"
            f"Geometry Control File == deep/child_{name}.trd\n",
            encoding="utf-8",
        )
        (root / f"model/deep/child_{name}.trd").write_text(
            f"Read Grid Zpts == ../../data/terrain_{name}.asc\n",
            encoding="utf-8",
        )
    (root / "model/inline.trd").write_text(
        "Read Grid Zpts == ../data/inline.asc\n", encoding="utf-8"
    )
    (root / "rain/rain.trfc").write_text(
        "Read Grid RF == index.csv\n", encoding="utf-8"
    )
    (root / "rain/index.csv").write_text(
        "0,../data/rain.asc\n", encoding="utf-8"
    )
    (root / "bc/boundaries.csv").write_text(
        "Name,Source,Column 1,Column 2\nInlet,inflow.csv,Time,Flow\n",
        encoding="utf-8",
    )
    (root / "bc/inflow.csv").write_text("Time,Flow\n0,1\n", encoding="utf-8")
    with sqlite3.connect(root / "bc/boundaries.gpkg") as con:
        con.execute("CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY)")
        con.execute("INSERT INTO gpkg_contents VALUES ('2d_bc_lines')")
        con.execute("CREATE TABLE gpkg_geometry_columns "
                    "(table_name TEXT, column_name TEXT, geometry_type_name TEXT)")
        con.execute("INSERT INTO gpkg_geometry_columns VALUES ('2d_bc_lines', 'geom', 'LINESTRING')")
        con.execute('CREATE TABLE "2d_bc_lines" (fid INTEGER PRIMARY KEY, geom BLOB, '
                    "Type TEXT, Flags TEXT, Name TEXT, f4 TEXT, f5 TEXT, f6 TEXT, f7 TEXT, b REAL)")
        con.execute('INSERT INTO "2d_bc_lines" (Type, Flags, Name) VALUES (?, ?, ?)', ("QT", "", "Inlet"))
    for name in ("terrain_EXG.asc", "terrain_DEV.asc", "inline.asc", "rain.asc"):
        (root / "data" / name).touch()
    return top


@pytest.mark.parametrize("configured", [False, True])
def test_relative_nested_model_matches_absolute(tmp_path: Path, monkeypatch, configured: bool) -> None:
    top = _model(tmp_path)
    monkeypatch.chdir(tmp_path)
    relative = top.relative_to(tmp_path)
    flags = ["-s1 EXG -e1 Q10", {"s1": "DEV", "e1": "Q100"}, "-s1 EXG -e1 Q10"]
    options = ValidationOptions(check_raster_metadata=False, check_crs=False,
                                check_bc_csv_headers=True)
    absolute_model = TCF(top)
    relative_model = TCF(relative, config=TCFConfig(tcf=relative)) if configured else TCF(relative)
    # Eager output path semantics must not change as part of deferred anchoring.
    assert relative_model.log_folder_path() == relative.parent / "log"

    absolute = absolute_model.collect_file_dependencies(flags)
    assert absolute.passed, absolute.runs
    with patch.object(Path, "stat", side_effect=AssertionError("stat")), \
         patch.object(Path, "open", side_effect=AssertionError("open")), \
         patch.object(TuflowPath, "glob", side_effect=AssertionError("glob")):
        rel = relative_model.collect_file_dependencies(flags)
        fallback = collect_fallback_dependencies(relative_model, flags)
    assert rel.passed, rel.runs
    assert rel.runs == fallback.runs
    assert _runs(rel) == _runs(absolute)
    assert any(ref.reference.path_pattern.name == "child_EXG.trd"
               for ref in rel.runs[0].input_references)
    assert any(ref.reference.path_pattern.name == "inline.trd"
               for ref in rel.runs[0].input_references)
    assert any(ref.reference.path_pattern.name == "rain.trfc"
               for ref in rel.runs[0].input_references)
    assert {source.path_pattern.name for source in rel.runs[0].database_sources} >= {"rain.asc", "inflow.csv"}
    for run in rel.runs:
        assert all(ref.path_pattern.is_absolute() for ref in run.file_references)
        assert all(item.owner_control_file.is_absolute() for item in run.input_references)

    expected = validate_batch_inputs(absolute_model, flags, options=options)
    assert expected.passed, expected.issues
    for model in (relative_model, relative, str(relative), top):
        result = validate_batch_inputs(model, flags, options=options)
        assert result.passed, result.issues
        assert _report(result) == _report(expected)
    # Retain the parsed model's original base when the caller later changes cwd.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    changed_cwd = validate_batch_inputs(relative_model, flags, options=options)
    assert changed_cwd.passed, changed_cwd.issues
    assert _report(changed_cwd) == _report(expected)


def test_relative_command_expanded_path_is_anchored_once(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = TCFConfig(control_file=Path("project/runs/model.tcf"), init_from_tcf=False)
    cmd = Command("Geometry Control File == ../model/geometry.tgc", cfg)
    ref = make_file_reference(cmd)
    assert ref.base_directory == tmp_path / "project/runs"
    assert ref.path_pattern == tmp_path / "project/runs/../model/geometry.tgc"


def test_relative_missing_file_retains_owning_command(tmp_path: Path, monkeypatch) -> None:
    top = _model(tmp_path)
    monkeypatch.chdir(tmp_path)
    missing = top.parent.parent / "data/terrain_DEV.asc"
    missing.unlink()
    flags = ["-s1 EXG", "-s1 DEV"]
    options = ValidationOptions(check_raster_metadata=False, check_crs=False)
    absolute = validate_batch_inputs(top, flags, options=options)
    relative = validate_batch_inputs(top.relative_to(tmp_path), flags, options=options)
    assert relative.dependencies.passed
    assert _report(relative) == _report(absolute)
    assert not relative.passed
    assert all(issue.run_index == 1 for issue in relative.issues)
    assert any(issue.status == "missing" and Path(os.path.normpath(issue.path)) == missing
               and issue.owner_control_file.name == "child_DEV.trd"
               and issue.command_index >= 0 for issue in relative.issues)


def test_relative_tcf_with_cached_spatial_database(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    with sqlite3.connect(root / "code.gpkg") as con:
        con.execute("CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY)")
        con.execute("INSERT INTO gpkg_contents VALUES ('2d_code')")
    top = root / "model.tcf"
    top.write_text("Spatial Database == code.gpkg\nRead GIS Code == 2d_code\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    options = ValidationOptions(check_crs=False, check_raster_metadata=False)
    expected = validate_batch_inputs(top, [""], options=options)
    result = validate_batch_inputs(Path("project/model.tcf"), [""], options=options)
    assert expected.passed, expected.issues
    assert result.passed, result.issues
    assert _report(expected) == _report(result)


@pytest.mark.skipif(os.name == "nt", reason="Linux case and symlink semantics")
def test_relative_case_policy_preserves_alias_spelling(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "project").mkdir()
    actual = tmp_path / "project/Geometry.TGC"
    actual.write_text("Start Time == 0\n", encoding="utf-8")
    alias = tmp_path / "project/Alias.TGC"
    alias.symlink_to(actual.name)
    top = tmp_path / "project/model.tcf"
    top.write_text("Geometry Control File == alias.tgc\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    options = ValidationOptions(case_sensitivity=2, check_crs=False)
    expected = validate_batch_inputs(top, [""], options=options)
    result = validate_batch_inputs(Path("project/model.tcf"), [""], options=options)
    assert expected.passed, expected.issues
    assert result.passed, result.issues
    assert _report(expected) == _report(result)
    # The syntactic dependency is the requested alias, not its physical target.
    assert result.dependencies.runs[0].file_references[0].path_pattern.name == "alias.tgc"
    assert any(item.owner_control_file.name == "Alias.TGC"
               for item in result.dependencies.runs[0].ordered_inputs)
