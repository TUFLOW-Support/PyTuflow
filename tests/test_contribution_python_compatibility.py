"""Compatibility contracts for the contribution, independent of legacy TCF loading."""

from __future__ import annotations

import sys
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, get_type_hints

import pytest

from pytuflow._tmf.dependency_records import BatchDependencyRun, BatchInputCommand
from pytuflow._tmf.options import CaseSensitivity, FileResolution, parse_case_sensitivity
from pytuflow.validation import ValidationFinding, ValidationOptions, ValidationReport, validate_dependencies


@pytest.mark.parametrize("value", ["eager", "deferred"])
def test_file_resolution_string_contract(value: str) -> None:
    mode = FileResolution(value)
    assert isinstance(mode, str)
    assert mode == value
    assert str(mode) == value
    assert format(mode, ">12") == format(value, ">12")
    assert hash(mode) == hash(value)
    assert {mode: 1}[value] == 1


def test_record_compatibility_and_frozen_semantics() -> None:
    options = ValidationOptions(case_sensitivity=2)
    assert options.case_sensitivity is CaseSensitivity.FILENAME_INSENSITIVE
    assert parse_case_sensitivity(0) is CaseSensitivity.STRICT
    assert replace(options, io_workers=4).io_workers == 4
    assert options.io_workers == 1
    with pytest.raises(FrozenInstanceError):
        setattr(options, "io_workers", 2)
    finding = ValidationFinding(0, "", "present", "file", Path("input.csv"))
    report = ValidationReport((finding,), 1, 1, 0, 0, 0)
    assert report.passed
    assert not report.warnings
    assert replace(finding, status="missing").status == "missing"
    command = BatchInputCommand("id", 0, None, 1, "Read File", "Read File == a.trd", 0)
    run = BatchDependencyRun(0, "", (), (), (), ordered_inputs=(command,))
    assert run.ordered_inputs == (command,)
    for record in (options, finding, report, command, run):
        assert hasattr(record, "__dict__") == (sys.version_info < (3, 10))
    assert get_type_hints(ValidationOptions)["case_sensitivity"] == Optional[CaseSensitivity] | int
    assert get_type_hints(ValidationFinding)["path"] == Optional[Path]
    assert get_type_hints(BatchInputCommand)["owner_control_file"] == Optional[Path]


def test_direct_file_inspection_on_supported_interpreter(tmp_path: Path) -> None:
    source = tmp_path / "source.csv"
    source.write_text("time,flow\n0,1\n", encoding="utf-8")
    ref = SimpleNamespace(
        path_pattern=source, layer_pattern=None, origin="BC Database",
        database_kind=None, csv_columns=None, unresolved_variables=(),
        requires_raster_metadata_scan=False, requires_vector_crs_scan=False,
    )
    projection = SimpleNamespace(runs=(BatchDependencyRun(0, "", (ref,), (), ()),))
    options = ValidationOptions(check_raster_metadata=False, check_crs=False, case_sensitivity=0)
    report = validate_dependencies(projection, options=options)
    assert report.passed
    assert report.files_examined == 1
    source.unlink()
    report = validate_dependencies(projection, options=options)
    assert not report.passed
    assert any(finding.status == "missing" for finding in report.findings)


def test_crs_runtime_type_alias_and_raster_metadata(tmp_path: Path) -> None:
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from pytuflow._crs_validation import CRSLayer, VectorCRSResult, parse_crs, same_crs
    from pytuflow._raster_metadata import inspect_raster_headers

    # These aliases are evaluated at import time, including on Python 3.9.
    assert CRSLayer == tuple[Optional[str], Optional[str], str]
    assert VectorCRSResult == dict[tuple[Optional[str], bool], tuple[CRSLayer, ...]]
    path = tmp_path / "grid.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=2, height=2, count=1,
        dtype="float32", crs="EPSG:28350", transform=from_origin(100, 200, 1, 1),
    ) as dataset:
        dataset.write(np.ones((2, 2), dtype="float32"), 1)
    result, opens, crs = inspect_raster_headers(
        path, [None], maximum_subdatasets=64, include_crs=True,
    )
    assert result[None][0] == "present"
    assert opens == 0
    assert same_crs(parse_crs(crs[None]), parse_crs("EPSG:28350"))
