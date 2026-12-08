# PyTuflow

![](docs/assets/TUFLOW.png)

**PyTUFLOW** is a library that acts as an API for your TUFLOW model. It allows easy interaction with the model results,
contains a number of useful utilities for building TUFLOW models, and contains some useful parsers for files within the
TUFLOW eco-system.

## Documentation

The documentation for PyTUFLOW can be found at: https://docs.tuflow.com/pytuflow/

## Installation

You can install PyTUFLOW using pip.

```bash
pip install pytuflow
```

## Dependencies

Most dependencies are automatically installed when you install pytuflow. There are a few additional dependencies
that are not automatically installed, but are very useful as they will extend the functionality of pytuflow. These
are:

- **netCDF4**: This is required for reading any netCDF files, for example, the ``NC`` time-series output format, or
  the ``NC`` map output format. It also allows for reading of the ``XMDF`` header information.
- **GDAL**: This is required for reading GIS files, which extends the :class:`GisInput<pytuflow.GisInput>` class and
  allows the use of GIS files as locations to extract data from map outputs.
- **shapely**: Needed for extracting section data from map output formats.
- **QGIS**: Currently QGIS is required for extracting data from `XMDF`, `NCMesh`,
  and `CATCHJson` output formats. We hope to remove this dependency in the future,
  but for now, it is required for these particular output formats. It isn't required for using ``pytuflow`` in general.

One of the trickiest libraries to install is GDAL. For Windows, you can download pre-compiled binaries from
here: https://github.com/cgohlke/geospatial-wheels/releases.

For QGIS, there are some broad instructions on how to set up a [QGIS environment](https://docs.tuflow.com/pytuflow/examples/working_with_tuflow_outputs/#qgis-environment) in the output examples.

## Quickstart

The best place to get started is the [Load and Run a TUFLOW Model](https://docs.tuflow.com/pytuflow/examples/tcf_load_and_run/) example, or to browse through the other
[Examples](https://docs.tuflow.com/pytuflow/examples/).

## Check inputs for multiple TUFLOW runs

Use batch input validation to check the files needed by specific scenario and event runs before launching TUFLOW. Pass the simulation flags you intend to run:

```python
from pathlib import Path
from pytuflow import TCF, validate_batch_inputs

model = TCF(Path("runs/model.tcf").resolve())
run_flags = ["-s1 Existing -e1 Q10", "-s1 Proposed -e1 Q100"]
report = validate_batch_inputs(model, run_flags)

if not report.passed:
    for issue in report.issues:
        print(issue.run_index, issue.status, issue.path, issue.detail)
```

Validation checks required input files, supported GIS layers and their companion files, boundary-condition CSV column references, and recognised files linked from GIS attributes. Findings identify the affected run and source. Missing, ambiguous or unsupported inputs are reported rather than assumed valid.

Raster headers and CRS consistency are checked **by default**. The model projection defined in the TCF is the expected CRS; without it, the validator **warns once per selected run** and compares spatial inputs with one another where possible. This warning is issued even when all input CRSs agree. CRS mismatches and missing metadata also produce **non-blocking warnings**:

```python
from pytuflow import ValidationOptions

report = validate_batch_inputs(model, run_flags)
for warning in report.warnings:
    print(warning.run_index, warning.path, warning.detail)

# Each check can be disabled independently.
faster = ValidationOptions(check_raster_metadata=False, check_crs=False)
```

Independently of validation options, loading a TCF that contains no GIS Projection or TIF Projection declaration logs a general warning through PyTUFLOW's logger. With CRS validation enabled, an affected selected run also receives a separate advisory finding.

Rasterio is opened lazily and once per unique raster source, with CRS read during that same open. GeoPackage CRS uses safe read-only SQLite and other selected vector CRS uses metadata-only Pyogrio. The optional controls remain available for network and cold storage. No grid alignment, resolution, extent, pixel or vector-feature checks are performed. NetCDF variables follow a bounded policy; see the detailed example.

To collect a run's file references **without physically checking those inputs**, use the parsed model:

```python
dependencies = model.collect_file_dependencies(run_flags)
```

Initial model loading still parses control files and may read input databases. Both APIs use only the supplied flags; they do not generate scenario/event combinations or execute TUFLOW. Input validation does not establish hydraulic correctness or validate raster data contents.

See [Validating Inputs for Multiple TUFLOW Runs](docs/examples/validating_batch_inputs.rst) for an introduction and links to the API documentation.

## Development

The code base can be cloned from GitHub:

```bash
git clone https://github.com/TUFLOW-Support/PyTuflow.git --recurse-submodules
```

Dependencies can be installed using the `requirements-dev.txt` file:

```bash
pip install -r requirements-dev.txt
```

GDAL python bindings will also need to be installed separately. Version 3.8 or later is preferred.

### Building the Docs

To build the documentation, navigate to the `docs` folder and run:

```bash
# from the pytuflow project root directory
cd docs
.\make.bat dirhtml
```

To serve the documentation locally, you can use (on Windows):

```bash
.\serve.ps1
```

### Running Tests

PyTUFLOW uses `unittest` and `pytest` for testing depending on which module is being tested.

To run tests for the `time series` output classes:

```bash
# from the pytuflow project root directory
python -m unittest tests.test_time_series
```

To run tests for the `map output` classes, you will need to run within a QGIS Python environment:

```bash
# from the pytuflow project root directory
python -m unittest tests.test_map_output
```

To run the `tmf` tests on Windows:

```bash
# from the pytuflow project root directory
cd pytuflow/_tmf
pytest tests/unit_tests/
```

To run the `fm_to_estry` unit tests:

```bash
# from the pytuflow project root directory
cd pytuflow/_fm_to_estry
python -m unittest discover -s tests/unit_tests
```

To run the `fm_to_estry` integration tests:

```bash
# from the pytuflow project root directory
cd pytuflow/_fm_to_estry
python -m unittest discover -s tests/integration_tests
```

### Building the Package

```bash
# from the pytuflow project root directory
python -m build --wheel
```

## LICENCE

MIT LICENCE (see `LICENSE` file for details).
