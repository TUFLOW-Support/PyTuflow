"""Optional, read-only physical validation of parsed TUFLOW input references.

Dependency collection and control-file interpretation remain entirely separate.
This module accepts immutable per-run dependency projections and inspects only
the selected source paths, GeoPackage metadata, optional raster headers and BC CSV headers.
Inspection does not execute TUFLOW or require the QGIS runtime.
"""

from __future__ import annotations

import csv
import os
import stat
from collections import defaultdict
from collections.abc import Collection, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, Optional, Protocol, TYPE_CHECKING

from ._compat import DATACLASS_SLOTS
from ._tmf.gpkg_safety import check_gpkg_safety, read_gpkg_layer_names
from ._tmf.options import CaseSensitivity, parse_case_sensitivity

if TYPE_CHECKING:
    from pyproj import CRS

    from ._tmf.cf.tcf import TCF
    from ._tmf.dependency_records import BatchDependencyRun
    from ._tmf.file_reference import FileReference

ValidationStatus = Literal["present", "missing", "unresolved", "unsupported"]
ValidationKind = Literal[
    "file", "layer", "csv_header", "raster_metadata",
    "crs", "attribute", "context",
]


class DependencyProjection(Protocol):
    """Immutable per-run dependency records accepted by the physical inspector."""

    @property
    def runs(self) -> tuple[BatchDependencyRun, ...]:
        """Return the immutable run dependencies to inspect."""
        ...


@dataclass(frozen=True, **DATACLASS_SLOTS)
class ValidationOptions:
    r"""Configure the checks and resource limits used by the validation functions.

    Used by :func:`~pytuflow.validate_dependencies` and :func:`~pytuflow.validate_batch_inputs`.

    Parameters
    ----------
    check_files : bool, default True
        *validation check*

        If ``True``, checks that each file referenced by the model exists. If ``False``, files are not inspected and
        each is reported as ``unsupported``, so validation will not pass.

        When used in :func:`~pytuflow.validate_batch_inputs`, setting ``check_files=False`` also stops linked
        boundary sources from being discovered, since those depend on the primary files being found.
    check_gpkg_layers : bool, default True
        *validation check*

        If ``False``, layers are not checked for existence within GPKG databases, and a missing layer is not reported.
        Unlike ``check_files``, skipping this check does not cause layers to be reported as ``unsupported``.

        This setting does not affect :func:`~pytuflow.validate_batch_inputs` when reading GIS attributes to find linked
        boundary sources.
    check_bc_csv_headers : bool, default False
        *validation check*

        If ``True``, checks that the two column names given for each BC database entry exist in the header of its
        source CSV file, and that each appears only once.

        The class default is ``False``, however :func:`~pytuflow.validate_batch_inputs` will enable
        this option if no :class:`~pytuflow.ValidationOptions` is supplied.
    check_crs : bool, default True
        *validation check*

        If ``True``, absent, invalid, or inconsistent raster/vector coordinate
        reference systems (CRS) will be reported as advisory warnings.
    check_raster_metadata : bool, default True
        *validation check*

        If ``True``, each referenced raster is opened, in read-only mode, and the header is confirmed to be readable
        with non-zero width, height, and band count.

        For NetCDF inputs that reference a variable:

        .. code-block:: tuflow

            Read GRID Zpts == dataset.nc >> variable

        The check will confirm that exactly one variable with that name exists and is usable. The variable
        name is case-sensitive regardless of the ``case_sensitivity`` setting.

        If a NetCDF raster without a variable name is provided, the check confirms that the file contains at least one
        usable raster, but does not confirm which variable TUFLOW will read.

        Pixel data is not read.
    io_workers : int, default 1
        *resource limit*

        The maximum number of files that can be validated concurrently (1 to 32).

        Each file is checked by a single worker, which runs all of that file's checks (existence, CRS, etc.).
        Increasing this number can be beneficial on slow network storage, or for models with a large number of files,
        e.g. a model with a lot of boundary entries.

        Multiple references to the same file are read once.
    maximum_directory_entries : int, default 50000
        *resource limit*

        The maximum number of entries read when listing a directory (files and subfolders). If the limit is exceeded,
        the file is reported as ``unresolved``.

        This only applies on Linux when the case sensitivity is ``1``, ``2`` or ``3``. In
        :func:`~pytuflow.validate_batch_inputs`, a ``case_sensitivity=None`` uses the parsed model's setting. In
        :func:`~pytuflow.validate_dependencies`, ``None`` means no case matching is done.
    maximum_header_lines : int, default 5
        *resource limit*

        The maximum number of lines read from the top of a BC CSV file when looking for the header row (the row
        containing the column names the database entry refers to). If no header is found in that many lines, the file is
        reported as ``unresolved``.

        This only applies if ``check_bc_csv_headers=True``.
    maximum_header_bytes : int, default 1048576
        *resource limit*

        The maximum total number of bytes read from the start of a BC CSV file while looking for the header row. This
        protects against very large or malformed files. If the limit is reached before a header is found, the file is
        reported as ``unresolved``.

        This only applies if ``check_bc_csv_headers=True``.
    maximum_raster_subdatasets : int, default 64
        *resource limit*

        The maximum number of subdatasets (raster variables) a NetCDF file may contain for its variables to be
        inspected. If a file has more, a named variable will not be checked and is reported as ``unsupported``.

        This only applies if ``check_raster_metadata=True`` or ``check_crs=True``.
    case_sensitivity : CaseSensitivity | int | None, default None
        *filename matching*

        Filename case matching on Linux, mirroring TUFLOW's case sensitivity CLI flags - ``-cs0``, ``-cs1``, ``-cs2``,
        ``-cs3``. Ignored on Windows. The options are:

        - ``0`` (``STRICT``): filenames must match exactly.
        - ``1`` (``EXTENSION_INSENSITIVE``): the file extension may differ in case.
        - ``2`` (``FILENAME_INSENSITIVE``): the whole filename may differ in case.
        - ``3`` (``FILEPATH_INSENSITIVE``): the folders and filename named in the reference may differ in case
          (TUFLOW 2027.0.0 and later). Folders that a relative reference is resolved from must still match exactly.

        Folder names must match exactly in every mode except ``3``.
        If ``case_sensitivity`` is set explicitly, a file that cannot be found (after applying the case rules above) is
        reported as missing.

        If ``None`` on Linux, a file not found with its exact spelling is reported as ``unsupported``, because the
        validator can't tell whether TUFLOW would find it. :func:`~pytuflow.validate_batch_inputs` uses the model's own
        policy when this is ``None``, and raises ``ValueError`` if you give one that conflicts with it.

    Raises
    ------
    ValueError
        If a resource limit is not a positive value, or ``io_workers`` is not between 1 and 32.

    Notes
    -----
    Raster header and CRS checks are independent; disable both to avoid opening raster metadata.

    Supplied :class:`~pytuflow.ValidationOptions` objects are used as configured, rather than merging them with the
    defaults of :func:`~pytuflow.validate_batch_inputs`.

    Examples
    --------
    See the following locations for examples:

    - :ref:`Examples - validating batch inputs<validating_batch_inputs>`
    - :func:`~pytuflow.validate_batch_inputs`
    - :func:`~pytuflow.validate_dependencies`
    """

    check_files: bool = True
    check_gpkg_layers: bool = True
    check_bc_csv_headers: bool = False
    check_crs: bool = True
    check_raster_metadata: bool = True
    io_workers: int = 1
    maximum_directory_entries: int = 50_000
    maximum_header_lines: int = 5
    maximum_header_bytes: int = 1_048_576
    maximum_raster_subdatasets: int = 64
    case_sensitivity: Optional[CaseSensitivity] | int = None

    def __post_init__(self) -> None:
        """Reject invalid resource limits and filename-case modes."""
        if self.case_sensitivity is not None:
            object.__setattr__(
                self, "case_sensitivity", parse_case_sensitivity(self.case_sensitivity)
            )
        if not 1 <= self.io_workers <= 32:
            raise ValueError("io_workers must be between 1 and 32")
        if min(
            self.maximum_directory_entries,
            self.maximum_header_lines,
            self.maximum_header_bytes,
            self.maximum_raster_subdatasets,
        ) < 1:
            raise ValueError("Inspection limits must be positive")


@dataclass(frozen=True, **DATACLASS_SLOTS)
class ValidationFinding:
    r"""Record the status of one input and its source-command provenance.

    Attributes
    ----------
    run_index : int
        Zero-based index of the requested run.
    flags : str
        Display representation of the run's scenario and event flags.
    status : {'present', 'missing', 'unresolved', 'unsupported'}
        Outcome of the check. Anything other than ``present`` is not a pass, although advisory ``warning``
        findings do not fail the validation (see ``severity``).

        - ``present``: the check ran and the input was found as required.
        - ``missing``: the check ran and the input was not found, for example a file that does not exist.
        - ``unresolved``: the check could not be completed because something prevented it from running or from
          establishing the answer. Examples include an unresolved TUFLOW variable in the path, a file that was
          found but could not be read, a GIS layer that cannot be matched, or a run whose inputs could not be
          collected.
        - ``unsupported``: the check cannot be performed for the options or input given, so no answer is possible
          without changing them. Examples are ``check_files=False`` or a Linux file that is not found when
          ``case_sensitivity`` is ``None``, so the filename case rules are not known.
    kind : {'file', 'layer', 'csv_header', 'raster_metadata', 'crs', 'attribute', 'context'}
        The type of check that produced this finding. For details on each check, see
        :class:`~pytuflow.ValidationOptions`.

        - ``file``: Checks on the file itself, for example that a referenced ``.shp`` exists and can be opened.
        - ``layer``: The check on layers inside a GeoPackage database, for example that a referenced layer exists.
        - ``csv_header``: Checks on the column names a CSV must contain, for example the ``bc_dbase.csv`` time and
          value header columns used by a boundary condition source file.
        - ``raster_metadata``: Checks that a raster header is readable, for example that it has non-zero width,
          height and band count.
        - ``crs``: Checks the coordinate reference system, for example that a GIS file's CRS matches the model's
          projection. These are advisory warnings (see ``severity``).
        - ``attribute``: Checks on GIS attributes that link to other inputs, for example a boundary
          name that must exist in the ``bc_dbase.csv``.
        - ``context``: Reported when the run's inputs could not be collected, for example because a database
          could not be loaded while parsing the model. It is the only finding for that run, because none of
          the run's other inputs are checked.
    path : Path or None
        Concrete source path, when available.
    detail : str
        Diagnostic detail, if available. If the ``status`` attribute is not ``present``, this field will
        contain additional detail explaining why.
    layer : str or None
        Selected GIS layer or raster variable, when applicable.
    origin : str
        Origin of the input reference. For example, the command that references the file being checked.
    input_uuid : str
        Identifier of the original parsed input. This can be used to find the original input
        in the model via :meth:`TCF.input() <pytuflow.TCF.input>`.
    command_index : int
        Position of the command among the run's active commands, in the order they are read, starting at 0 and
        continuing across the TCF and any control files it reads. -1 when unavailable.
    owner_control_file : Path or None
        Control file that contains the command, for example the ``.tcf``, ``.tgc``, or ``.ecf``. A file referenced
        from a database is owned by the control file that references the database. For example, a boundary file
        will be owned by the ``.tcf``.
    database_kind : str or None
        Database role of a source reference, when applicable. That is, this reports the database type, for example
        ``materials`` for material files, ``bc`` for BC Databases.
    source_pattern : Path or None
        The path exactly as the model references it, set only when it differs from ``path`` because case resolution
        (``case_sensitivity``) found a differently cased file. ``None`` otherwise.
    csv_columns : tuple of str or None
        Required named CSV column selectors, when applicable.
    severity : {'error', 'warning'}
        Whether the finding counts as a failure. 
        
        - ``'error'``: a finding that isn't ``present`` causes the validation to fail.
        - ``'warning'``: the finding is reported, but never fails the validation.

    Notes
    -----
    A file that is referenced by several runs or commands is reported once for each, so the same path can appear in more
    than one finding. Use ``run_index`` and ``input_uuid`` to tell them apart.

    Examples
    --------
    ``ValidationFinding`` is generated during validation checks performed by :func:`~pytuflow.validate_dependencies` and
    :func:`~pytuflow.validate_batch_inputs`. The example below assumes the findings have been produced and are contained
    within a :class:`ValidationReport` instance.

    .. code-block:: python

        model = ...   # the TCF that was validated
        report = ...  # the ValidationReport returned by the validation

        # create a 2 level grouping
        #  Level 1: first level is the simulation
        #  Level 2: within each simulation, group issues by control file
        issues_grouped = {}
        for finding in report.issues:
            run_detail = f'Simulation {finding.run_index}: {finding.flags}'
            if not finding.input_uuid:  # e.g. a 'context' finding is not linked to an input
                print(f'{run_detail}:\n  {finding.detail}')
                continue
            inp = model.input(finding.input_uuid)
            issues_grouped.setdefault(run_detail, {}).setdefault(inp.parent, []).append((inp, finding.detail))

        # print grouped findings
        for run_detail, cf_group in issues_grouped.items():
            print(run_detail)
            for cf, issues in cf_group.items():
                print(f'    Control File:  {cf}')
                for inp, detail in issues:
                    print(
                        f'        Input:           line {inp.line_number}: {inp}\n'
                        f'        Reported Issue:  {detail}\n'
                    )

    The output would look something like:

    .. code-block:: text

        Simulation 0: -s1 5m -s2 EXG
            Control File:  EG16_~s1~_~s2~_003.tcf
                Input:           line 34: Read Materials File == ..\model\materials.csv
                Reported Issue:  Input source file does not exist

        Simulation 1: -s1 5m -s2 D01
            Control File:  EG16_~s1~_~s2~_003.tcf
                Input:           line 34: Read Materials File == ..\model\materials.csv
                Reported Issue:  Input source file does not exist

        Simulation 2: -s1 5m -s2 D02
            Control File:  EG16_~s1~_~s2~_003.tcf
                Input:           line 34: Read Materials File == ..\model\materials.csv
                Reported Issue:  Input source file does not exist
    """

    run_index: int
    flags: str
    status: ValidationStatus
    kind: ValidationKind
    path: Optional[Path]
    detail: str = ""
    layer: Optional[str] = None
    origin: str = ""
    input_uuid: str = ""
    command_index: int = -1
    owner_control_file: Optional[Path] = None
    database_kind: Optional[str] = None
    source_pattern: Optional[Path] = None
    csv_columns: Optional[tuple[str, ...]] = None
    # CRS findings are advisory; their unresolved status is not a failed preflight.
    severity: Literal["error", "warning"] = "error"


@dataclass(frozen=True, **DATACLASS_SLOTS)
class ValidationReport:
    """Report physical preflight findings for selected scenario/event runs.

    Attributes
    ----------
    findings : tuple[ValidationFinding, ...]
        Findings in original run and requirement order.
    run_count : int
        Number of requested runs.
    files_examined : int
        Number of distinct file inspections.
    geopackages_examined : int
        Number of distinct GeoPackage inspections.
    csv_headers_examined : int
        Number of distinct CSV header inspections.
    directories_scanned : int
        Number of directory scans used to resolve filename case.
    raster_sources_examined : int
        Number of unique raster root-open attempts after ordinary file checks.
    raster_subdatasets_opened : int
        Number of additional NetCDF subdataset open attempts, excluding root opens.
    crs_sources_examined : int
        Number of unique existing spatial paths inspected for CRS metadata.
    passed : bool
        True when at least one run was inspected and every finding is
        present or advisory.
    warnings : tuple of ValidationFinding
        Advisory CRS diagnostics in report order.
    issues : tuple of ValidationFinding
        Findings that are neither present nor advisory (``missing``, ``unresolved`` or ``unsupported``) in report
        order. This is what makes ``passed`` false.

    Notes
    -----
    A report passes only if at least one run was inspected and every
    non-advisory finding is present. Counts represent deduplicated work
    within one validation invocation, not one read per run.
    """

    findings: tuple[ValidationFinding, ...]
    run_count: int
    files_examined: int
    geopackages_examined: int
    csv_headers_examined: int
    directories_scanned: int
    # Count unique existing raster source paths, not GDAL root/subdataset handles.
    raster_sources_examined: int = 0
    # Count additional NetCDF subdataset open attempts, excluding root opens.
    raster_subdatasets_opened: int = 0
    crs_sources_examined: int = 0

    @property
    def warnings(self) -> tuple[ValidationFinding, ...]:
        """Return advisory CRS diagnostics with original run provenance.

        Returns
        -------
        tuple of ValidationFinding
            Findings whose severity is warning, in report order.
        """
        return tuple(item for item in self.findings if item.severity == "warning")

    @property
    def issues(self) -> tuple[ValidationFinding, ...]:
        """Return the findings that prevent the report from passing.

        Returns
        -------
        tuple of ValidationFinding
            Missing, unresolved or unsupported findings, excluding warnings, in report order.
        """
        return tuple(
            item for item in self.findings
            if item.status != "present" and item.severity != "warning"
        )

    @property
    def passed(self) -> bool:
        """Indicate whether physical preflight passed.

        Returns
        -------
        bool
            True if the report contains at least one run and every finding
            is present or advisory; False otherwise.
        """
        return bool(self.run_count) and all(
            item.status == "present" or item.severity == "warning"
            for item in self.findings
        )


@dataclass(frozen=True, **DATACLASS_SLOTS)
class _Requirement:
    """Identify one requirement and its original run and command."""

    run_index: int
    flags: str
    path: Path
    layer: Optional[str]
    origin: str
    input_uuid: str
    command_index: int
    owner_control_file: Optional[Path]
    database_kind: Optional[str]
    csv_columns: Optional[tuple[str, ...]]
    unresolved: tuple[str, ...] = ()
    secondary_source: bool = False
    implicit_gpkg_layer: bool = False
    requires_raster_metadata_scan: bool = False
    requires_vector_crs_scan: bool = False
    base_directory: Optional[Path] = None


@dataclass(frozen=True, **DATACLASS_SLOTS)
class _Inspection:
    """Record an inspected file and its associated validation status."""

    status: ValidationStatus
    detail: str = ""
    layers: tuple[str, ...] = ()
    layer_error: str = ""
    csv_records: tuple[tuple[str, ...], ...] = ()
    csv_error: str = ""
    gpkg_examined: bool = False
    csv_examined: bool = False
    raster_results: tuple[tuple[Optional[str], ValidationStatus, str], ...] = ()
    raster_examined: bool = False
    raster_subdatasets_opened: int = 0
    # Raster CRS is captured during the same Rasterio open as its header.
    raster_crs: tuple[tuple[Optional[str], Optional[str]], ...] = ()
    # Each vector request may select one or several concrete GPKG layers.
    vector_crs: tuple[
        tuple[tuple[Optional[str], bool], tuple[tuple[Optional[str], Optional[str], str], ...]], ...
    ] = ()
    crs_examined: bool = False


@dataclass(**DATACLASS_SLOTS)
class _InvocationCache:
    """Private, short-lived physical inspection state shared by both batch passes.

    A batch owns this cache only until it returns. Reuse physical results
    already inspected in the first pass, while inspecting newly discovered
    dependencies and newly requested metadata in the final pass. No model
    or path state survives into a later validation invocation.
    """

    inspected: dict[Path, _Inspection] = field(default_factory=dict)
    literal_paths: dict[_CaseKey, Path] = field(default_factory=dict)
    literal_failures: dict[_CaseKey, tuple[ValidationStatus, str]] = field(default_factory=dict)
    directories_scanned: int = 0


def _implicit_gpkg_layer(reference: FileReference) -> bool:
    """Return whether the parser inferred the layer from the filename stem.

    The original syntactic value distinguishes a GeoPackage without a
    `>> layer` selector from an explicit layer selector.
    """
    if (
        reference.layer_pattern is None
        or reference.path_pattern.suffix.casefold() != ".gpkg"
    ):
        return False
    from ._tmf.tfpathlib import TuflowPath

    _, explicit_layer = TuflowPath(reference.expanded_value)._split_db_and_lyr()
    return (
        explicit_layer is None
        and reference.layer_pattern.casefold()
        == reference.path_pattern.stem.casefold()
    )


def _requirements(projection: DependencyProjection) -> tuple[
    list[_Requirement], list[ValidationFinding]
]:
    """Collect per-run physical requirements with provenance."""
    requirements: list[_Requirement] = []
    errors: list[ValidationFinding] = []
    for run in projection.runs:
        if run.error is not None:
            errors.append(
                ValidationFinding(
                    run.index, run.flags, "unresolved", "context", None,
                    "The inputs for this run could not be collected, so none of its files were "
                    "checked. If the cause is a file that could not be found while parsing, check "
                    "the model's case_sensitivity setting. " + run.error,
                )
            )
            continue  # Never inspect any partial references from a failed run.

        links = run.input_references
        if links:
            for link in links:
                reference = link.reference
                requirements.append(
                    _Requirement(
                        run.index,
                        run.flags,
                        reference.path_pattern,
                        reference.layer_pattern,
                        reference.origin,
                        link.input_uuid,
                        link.command_index,
                        link.owner_control_file,
                        reference.database_kind,
                        getattr(reference, "csv_columns", None),
                        reference.unresolved_variables,
                        implicit_gpkg_layer=_implicit_gpkg_layer(reference),
                        requires_raster_metadata_scan=reference.requires_raster_metadata_scan,
                        requires_vector_crs_scan=reference.requires_vector_crs_scan,
                        base_directory=getattr(reference, "base_directory", None),
                    )
                )
        else:
            # Callers can supply file references without optional command
            # provenance; still validate the files in that case.
            for reference in run.file_references:
                requirements.append(
                    _Requirement(
                        run.index,
                        run.flags,
                        reference.path_pattern,
                        reference.layer_pattern,
                        reference.origin,
                        "",
                        -1,
                        None,
                        reference.database_kind,
                        getattr(reference, "csv_columns", None),
                        reference.unresolved_variables,
                        implicit_gpkg_layer=_implicit_gpkg_layer(reference),
                        requires_raster_metadata_scan=reference.requires_raster_metadata_scan,
                        requires_vector_crs_scan=reference.requires_vector_crs_scan,
                        base_directory=getattr(reference, "base_directory", None),
                    )
                )

        activations = {
            activation.input_uuid: activation
            for activation in run.database_activations
        }
        for source in run.database_sources:
            owner = activations.get(source.input_uuid)
            if source.input_uuid and owner is None:
                errors.append(
                    ValidationFinding(
                        run.index,
                        run.flags,
                        "unresolved",
                        "context",
                        source.path_pattern,
                        "Secondary source has no matching active database declaration",
                        origin=source.owning_command,
                        input_uuid=source.input_uuid,
                        owner_control_file=source.owner_control_file,
                        database_kind=source.database_kind,
                    )
                )
                continue
            if owner is not None and owner.database_kind != source.database_kind:
                errors.append(
                    ValidationFinding(
                        run.index,
                        run.flags,
                        "unresolved",
                        "context",
                        source.path_pattern,
                        "Secondary source kind does not match its active database",
                        origin=source.owning_command,
                        input_uuid=source.input_uuid,
                        owner_control_file=source.owner_control_file,
                        database_kind=source.database_kind,
                    )
                )
                continue
            requirements.append(
                _Requirement(
                    run.index,
                    run.flags,
                    source.path_pattern,
                    source.layer_pattern,
                    source.owning_command,
                    source.input_uuid,
                    owner.sequence if owner is not None else -1,
                    source.owner_control_file,
                    source.database_kind,
                    getattr(source, "csv_columns", None),
                    secondary_source=True,
                    requires_raster_metadata_scan=source.requires_raster_metadata_scan,
                    requires_vector_crs_scan=source.requires_vector_crs_scan,
                    base_directory=getattr(source, "base_directory", None),
                )
            )
    return requirements, errors


_CaseKey = tuple[Path, Optional[Path]]


def _case_key(item: _Requirement, case_sensitivity: Optional[CaseSensitivity]) -> _CaseKey:
    """Key a case-resolution request; only -cs3 depends on the reference's base directory."""
    if case_sensitivity == CaseSensitivity.FILEPATH_INSENSITIVE:
        return item.path, item.base_directory
    return item.path, None


def _resolve_folder_case_paths(
    requested: Collection[_CaseKey], maximum_entries: int,
) -> tuple[
    dict[_CaseKey, Path],
    dict[_CaseKey, tuple[ValidationStatus, str]],
    int,
]:
    """Apply -cs3: relax each folder named in the reference, never its base directory."""
    resolved: dict[_CaseKey, Path] = {}
    failures: dict[_CaseKey, tuple[ValidationStatus, str]] = {}
    inventories: dict[Path, list[str]] = {}

    def names(directory: Path) -> list[str]:
        if directory not in inventories:
            listing: list[str] = []
            with os.scandir(directory) as entries:
                for index, entry in enumerate(entries):
                    if index >= maximum_entries:
                        raise ValueError(
                            "Folder case-resolution directory exceeds bounded scan limit"
                        )
                    listing.append(entry.name)
            inventories[directory] = listing
        return inventories[directory]

    for key in sorted(requested, key=lambda item: (str(item[0]), str(item[1]))):
        path, base = key
        try:
            path.stat()
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError as exc:
            failures[key] = ("unresolved", f"Cannot inspect literal input source: {exc}")
            continue
        else:
            resolved[key] = path
            continue

        if base is not None and path.is_relative_to(base):
            current, parts = base, path.relative_to(base).parts
        elif path.is_absolute():
            current, parts = Path(path.anchor), path.parts[1:]
        else:
            current, parts = Path(), path.parts
        try:
            for part in parts:
                if part == "..":
                    current = current / part
                    continue
                listing = names(current)
                matches = [part] if part in listing else [
                    name for name in listing if name.casefold() == part.casefold()
                ]
                if not matches:
                    current = path  # Ordinary _stat_source reports missing.
                    break
                if len(matches) != 1:
                    failures[key] = (
                        "unresolved",
                        f"Ambiguous TUFLOW -cs3 name {part} in {current}",
                    )
                    break
                current = current / matches[0]
            else:
                resolved[key] = current
                continue
            if key not in failures:
                resolved[key] = path
        except (FileNotFoundError, NotADirectoryError):
            resolved[key] = path
        except (OSError, ValueError) as exc:
            failures[key] = (
                "unresolved", f"Cannot inspect folder case-resolution directory: {exc}",
            )
    return resolved, failures, len(inventories)


def _resolve_literal_case_paths(
    requested: Collection[_CaseKey], *, case_sensitivity: Optional[CaseSensitivity],
    maximum_entries: int,
) -> tuple[
    dict[_CaseKey, Path],
    dict[_CaseKey, tuple[ValidationStatus, str]],
    int,
]:
    """Apply -cs1/-cs2/-cs3 to literal references with bounded directory scans.

    Exact spellings win without scans; missing spellings share an
    invocation-local directory inventory. -cs1 and -cs2 only relax the
    filename, so they scan the one parent directory. -cs3 relaxes every folder
    named in the reference, so it walks the path from its base directory,
    which itself is never relaxed.
    """
    if os.name == "nt":
        return {}, {}, 0
    if case_sensitivity == CaseSensitivity.FILEPATH_INSENSITIVE:
        return _resolve_folder_case_paths(requested, maximum_entries)
    if case_sensitivity not in (CaseSensitivity.EXTENSION_INSENSITIVE, CaseSensitivity.FILENAME_INSENSITIVE):
        return {}, {}, 0
    resolved, failures, scanned = _resolve_filename_case_paths(
        {path for path, _ in requested},
        case_sensitivity=case_sensitivity, maximum_entries=maximum_entries,
    )
    return (
        {(path, None): value for path, value in resolved.items()},
        {(path, None): value for path, value in failures.items()},
        scanned,
    )


def _resolve_filename_case_paths(
    requested: Collection[Path], *, case_sensitivity: CaseSensitivity,
    maximum_entries: int,
) -> tuple[
    dict[Path, Path],
    dict[Path, tuple[ValidationStatus, str]],
    int,
]:
    """Apply -cs1/-cs2 to literal names with one bounded scan per directory."""
    resolved: dict[Path, Path] = {}
    failures: dict[Path, tuple[ValidationStatus, str]] = {}
    grouped: dict[Path, list[Path]] = defaultdict(list)
    for path in sorted(requested):
        try:
            path.stat()
        except FileNotFoundError:
            grouped[path.parent].append(path)
        except OSError as exc:
            failures[path] = (
                "unresolved", f"Cannot inspect literal input source: {exc}"
            )
        else:
            resolved[path] = path

    scanned = 0
    for parent, siblings in grouped.items():
        scanned += 1
        try:
            names: list[str] = []
            with os.scandir(parent) as entries:
                for index, entry in enumerate(entries):
                    if index >= maximum_entries:
                        raise ValueError(
                            "Literal filename case-resolution directory "
                            "exceeds bounded scan limit"
                        )
                    names.append(entry.name)
        except (FileNotFoundError, NotADirectoryError):
            # The requested path remains missing; do not invent a match.
            for path in siblings:
                resolved[path] = path
            continue
        except (OSError, ValueError) as exc:
            for path in siblings:
                failures[path] = (
                    "unresolved",
                    f"Cannot inspect literal case-resolution directory: {exc}",
                )
            continue

        for path in siblings:
            if case_sensitivity == CaseSensitivity.EXTENSION_INSENSITIVE:
                matching = [
                    name for name in names
                    if Path(name).stem == path.stem
                    and Path(name).suffix.casefold() == path.suffix.casefold()
                ]
            else:
                matching = [
                    name for name in names if name.casefold() == path.name.casefold()
                ]
            if path.name in matching:
                resolved[path] = path
            elif len(matching) == 1:
                resolved[path] = parent / matching[0]
            elif not matching:
                resolved[path] = path  # Ordinary _stat_source reports missing.
            else:
                failures[path] = (
                    "unresolved",
                    f"Ambiguous TUFLOW -cs{case_sensitivity} filename {path.name} in {parent}",
                )
    return resolved, failures, scanned


def _shapefile_companions(path: Path) -> tuple[Path, Path]:
    """Require matching-stem, matching-case-style DBF and SHX files.

    On Linux no case-insensitive lookup is attempted. The same names are
    used by the attribute reader, including uppercase SHP/DBF/SHX sets.
    """
    suffix_case = str.upper if path.suffix.isupper() else str.lower
    return (
        path.with_suffix(suffix_case(".dbf")),
        path.with_suffix(suffix_case(".shx")),
    )


def _stat_source(path: Path) -> tuple[ValidationStatus, str]:
    """Check whether the input is an ordinary readable file."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return "missing", "Input source file does not exist"
    except OSError as exc:
        return "unresolved", f"Cannot inspect input source file: {exc}"
    if not stat.S_ISREG(info.st_mode):
        return "missing", "Expected a regular file, not a directory or other type"
    if path.suffix.casefold() == ".shp":
        for companion in _shapefile_companions(path):
            try:
                counterpart = companion.stat()
            except FileNotFoundError:
                return (
                    "missing",
                    (
                        f"Missing required Shapefile companion {companion.name}; "
                        "the SHP, DBF and SHX names must match"
                    ),
                )
            except OSError as exc:
                return "unresolved", f"Cannot inspect Shapefile companion {companion}: {exc}"
            if not stat.S_ISREG(counterpart.st_mode):
                return "missing", f"Shapefile companion is not a regular file: {companion}"
    if path.suffix.casefold() in {".mif", ".mid"}:
        # The existing MIDAttributes reader needs both files even for a
        # simple Read MI Code that does not reference secondary inputs.
        # Reuse its exact companion resolution, without opening GIS geometry.
        from ._tmf.gis_attr_driver import mapinfo_companion_path

        try:
            companion = mapinfo_companion_path(path)
            companion_info = companion.stat()
        except FileNotFoundError as exc:
            return "missing", f"Missing required MapInfo companion: {exc}"
        except OSError as exc:
            return "unresolved", f"Cannot inspect MapInfo companion for {path}: {exc}"
        if not stat.S_ISREG(companion_info.st_mode):
            return "missing", f"MapInfo companion is not a regular file: {companion}"
    if path.suffix.casefold() == ".gpkg":
        try:
            check_gpkg_safety(path, expected_stat=info)
        except (OSError, RuntimeError) as exc:
            return "unresolved", f"Cannot inspect GeoPackage journal state: {exc}"
    return "present", ""


def _gpkg_contents(path: Path) -> tuple[tuple[str, ...], str]:
    """Compatibility wrapper for the shared safe PyTUFLOW GeoPackage reader."""
    return read_gpkg_layer_names(path)


def _layer_status(
    requested: str, existing: tuple[str, ...], *, implicit: bool = False
) -> tuple[ValidationStatus, str]:
    """Check the selected GeoPackage layer against available names."""
    names = tuple(name.casefold() for name in existing)
    # A GeoPackage filename *stem* is a literal layer requirement, even if
    # spelled "all" or containing [bracket] syntax. TUFLOW's >> all rule
    # applies only to explicit layer selectors.
    if implicit:
        return (
            ("present", "") if requested.casefold() in names
            else ("missing", f"GeoPackage layer does not exist: {requested}")
        )
    pattern = requested.casefold().strip()
    if pattern == "all":
        matched = bool(names)
    else:
        matched = pattern in names
    if matched:
        return "present", ""
    return "missing", f"GeoPackage layer does not exist: {requested}"


def _strip_csv_inline_comment(
    line: str, inside_quotes: bool,
) -> tuple[str, bool]:
    """Apply the source reader's ! comment rule without stripping quoted text.

    Preserve physical record boundaries for csv.reader, including headers
    with comments after quoted columns and multiline quoted fields.
    """
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            if inside_quotes and index + 1 < len(line) and line[index + 1] == '"':
                index += 2  # Escaped double quote inside a quoted field.
                continue
            inside_quotes = not inside_quotes
        elif char == "!" and not inside_quotes:
            return line[:index] + ("\n" if line.endswith("\n") else ""), inside_quotes
        index += 1
    return line, inside_quotes


def _csv_records(
    path: Path, requested: Collection[tuple[str, ...]], *,
    lines_limit: int, bytes_limit: int,
) -> tuple[tuple[tuple[str, ...], ...], str]:
    """Read one bounded CSV snapshot, keeping each run's selectors independent.

    Stop after the first candidate header for *each* selector pair. The same
    physical file is opened once, but no other run's requested columns can
    change which header a given run selects. Never parse numeric series values.
    """
    rows: list[tuple[str, ...]] = []
    requirements = frozenset(
        frozenset(name.strip().casefold() for name in pair if name.strip())
        for pair in requested
        if len(pair) == 2 and all(name.strip() for name in pair)
    )
    selected: set[frozenset[str]] = set()
    try:
        with path.open("rb") as source:
            remaining = bytes_limit
            record_started = False
            inside_quotes = False

            def lines() -> Iterator[str]:
                """Yield bounded CSV rows while respecting multiline quoted fields."""
                nonlocal remaining, record_started, inside_quotes
                for number in range(lines_limit):
                    line = source.readline(remaining + 1)
                    if len(line) > remaining:
                        raise ValueError("CSV header exceeds bounded byte limit")
                    if not line:
                        return
                    remaining -= len(line)
                    decoded = line.decode("utf-8-sig" if number == 0 else "utf-8")
                    decoded, inside_quotes = _strip_csv_inline_comment(
                        decoded, inside_quotes
                    )
                    if not record_started and (
                        not decoded.strip() or decoded.lstrip().startswith("!")
                    ):
                        continue
                    record_started = True
                    yield decoded

            for record in csv.reader(lines(), strict=True):
                columns = tuple(column.strip() for column in record)
                if not any(columns):
                    record_started = False
                    continue
                rows.append(columns)
                names = {column.casefold() for column in columns}
                for needed in requirements - selected:
                    if needed & names:
                        selected.add(needed)
                if selected == requirements:
                    break
                record_started = False
        return tuple(rows), ""
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        # Headers found before a subsequent malformed record still count:
        # one unrelated, invalid selection must not invalidate a valid run.
        return tuple(rows), f"Cannot inspect CSV header: {exc}"


def _select_csv_header(
    rows: tuple[tuple[str, ...], ...], required: tuple[str, ...], *,
    lines_limit: int, read_error: str,
) -> tuple[tuple[str, ...], str]:
    """Find each requirement's *own* first matching header record."""
    requested = {name.strip().casefold() for name in required if name.strip()}
    for row in rows:
        if requested.intersection(name.casefold() for name in row):
            return row, ""
    return (), read_error or (
        f"No CSV header containing a required name within first {lines_limit} "
        "physical lines"
    )


def _header_status(
    header: tuple[str, ...], required: tuple[str, ...]
) -> tuple[ValidationStatus, str]:
    """Check that referenced BC CSV columns are unique and present."""
    if len(required) != 2 or any(
        not column.strip() or "<<" in column for column in required
    ):
        return "unsupported", "BC CSV requires two resolved named column selectors"
    counts: dict[str, int] = defaultdict(int)
    for column in header:
        counts[column.casefold()] += 1
    missing = list(dict.fromkeys(
        column for column in required
        if counts[column.strip().casefold()] == 0
    ))
    ambiguous = list(dict.fromkeys(
        column for column in required
        if counts[column.strip().casefold()] > 1
    ))
    if missing or ambiguous:
        problems: list[str] = []
        if missing:
            problems.append(f"Missing BC CSV columns: {', '.join(missing)}")
        if ambiguous:
            problems.append(f"Ambiguous BC CSV columns: {', '.join(ambiguous)}")
        return "unresolved", "; ".join(problems)
    return "present", ""


def validate_dependencies(
    projection: DependencyProjection,
    *,
    options: Optional[ValidationOptions] = None,
    model: Optional[TCF] = None,
    _invocation: Optional[_InvocationCache] = None,
) -> ValidationReport:
    r"""Inspect explicitly requested TUFLOW inputs without changing the model.

    Source references come from an already parsed run projection. No control
    file parsing, variable substitution, simulator execution or model edits
    occur. Use this function for direct physical inspection of a dependency
    inventory, or :func:`~pytuflow.validate_batch_inputs` to also discover
    GIS attribute-linked sources.

    Parameters
    ----------
    projection : DependencyProjection
        Object exposing the immutable ordered run records, such as the
        result of :meth:`~pytuflow.TCF.collect_file_dependencies`.
    options : ValidationOptions, optional
        Physical checks and resource limits. Defaults to ValidationOptions(),
        with files, GeoPackage layers, raster metadata and CRS enabled, and
        BC CSV headers disabled. To select the Linux filename policy for
        direct validation, specify case_sensitivity explicitly.
    model : TCF, optional
        Parsed model supplying TCF projection context for CRS comparison.
        Without it, selected spatial references are compared with one
        another, using available command provenance.
    _invocation : _InvocationCache, optional
        Private cache used only by the batch orchestrator to share results
        between physical passes. Leave unset for direct calls.

    Returns
    -------
    ValidationReport
        Ordered findings with original run and source-command ownership,
        together with deduplicated physical inspection counts.

    Raises
    ------
    ValueError
        If no runs are supplied, or if ``model`` is given and ``options.case_sensitivity`` is more relaxed than the
        model's own ``case_sensitivity``. The dependencies were collected using the model's policy, so files that
        policy could not find were never collected. A stricter validation policy is allowed.

    See Also
    --------
    validate_batch_inputs : Collect and validate a batch, including linked sources.
    TCF.collect_file_dependencies : Collect syntactic references without physical checks.
    ValidationOptions : Inspection options and limits.

    Notes
    -----
    File results are shared only within this invocation. Findings retain
    individual run and source-command provenance. Unresolved or unsupported
    requirements are not treated as valid. GeoPackages are inspected read-only. Active or uncheckpointed SQLite
    journals, unstable aliases and uncertain physical identities cannot be
    certified until the source files are stable.

    **Raster header validation**

    Raster root-open results are reused within a call, even when shared by many
    runs or commands. One header finding is retained for each affected source
    declaration and run. Missing files keep their ordinary ``missing`` file
    finding; no raster open or duplicate header failure is added. Failed run
    contexts and unresolved variables are not inspected. ``raster_sources_examined`` counts unique source
    root-open attempts after the ordinary file check; the separate
    ``raster_subdatasets_opened`` counts additional NetCDF subdataset open attempts.
    The separate ``crs_sources_examined`` counter counts unique existing spatial
    paths inspected for CRS metadata. Counts are per invocation; no cache is
    retained between validations.

    Supported raster inputs are selected primarily by TUFLOW parser command roles,
    including grid portions of mixed raster/vector commands and the grids selected
    by ``Read Grid RF`` CSV indexes. Recognised raster suffixes in supported GIS
    attribute-linked file references are also checked; unknown or extensionless
    linked grid formats remain file-existence checks only. Rasterio/GDAL drivers
    must support the format. Common supported header formats include GeoTIFF
    (``.tif``, ``.tiff``), ESRI ASCII Grid (``.asc``), ESRI floating grids
    (``.flt`` with its ``.hdr``), ERDAS IMG (``.img``), GDAL VRT (``.vrt``) and
    NetCDF (``.nc``, ``.nc4``, ``.cdf``). Available driver support depends on the
    installed Rasterio/GDAL build. No QGIS runtime or additional dependency is
    required. Source files and sidecars are never intentionally modified.

    For NetCDF, a root dataset with positive width, height and band count passes.
    When the root is only a container, a no-selector check opens advertised
    subdatasets until it finds one usable raster (up to the configured limit). A
    ``present`` finding in this case confirms **container-level** usability only;
    it does not certify a particular unnamed rainfall variable. When the parser
    provides an explicit ``>> variable`` selection, the checker instead requires
    an exact, case-sensitive NetCDF variable match and verifies **that specific**
    variable's header. A single-variable container may expose its raster as root
    bands without advertising subdatasets; an explicit selector is still opened
    by its exact variable name, rather than borrowing unrelated root bands.
    This supports parser-resolved ``>> variable`` selectors
    and ``NETCDF:\"file.nc\":variable`` paths. An unrelated valid variable cannot satisfy the request.
    Missing, ambiguous, unreadable or zero-band selected variables are
    ``unresolved``. A bandless NetCDF container may legitimately have no root
    geotransform; its specific Rasterio ``NotGeoreferencedWarning`` is filtered
    during NetCDF header inspection only, so strict Python warning policies do not
    abort valid subdataset inspection. Raster opens coordinate access to this
    short-lived filter so other raster workers do not inherit it; the filter is
    removed before metadata processing or handle closure. Missing CRS metadata is reported through
    the separate CRS warning policy. Other raster warnings are not broadly
    suppressed. Unsupported variable-selector syntax or an advertised
    subdataset count exceeding ``maximum_raster_subdatasets`` (default 64) is
    ``unsupported``. No arbitrary dataset-level fallback is applied to a named
    variable. Only simple GDAL NetCDF variable names are supported, not arbitrary
    GDAL virtual filename expressions or more complex variable selectors.

    All raster opens use Rasterio in read-only mode, disable GDAL persistent
    auxiliary metadata, and close their handles. No pixel reads, statistics or
    overviews are performed. Header validity cannot certify pixel-block
    readability, CRS suitability, coverage, cell alignment, NoData distribution,
    rainfall chronology or numerical/hydraulic correctness.

    **CRS consistency**

    With ``check_crs=True``, input raster and vector CRSs are compared with the
    selected TCF ``GIS Projection``, or the selected ``TIF Projection`` if no GIS
    projection is available. References follow each run's active scenario/event
    commands, not the last projection encountered while initially parsing all
    scopes. Projection files reuse the same inspected metadata; ``.prj`` sources
    are bounded CRS text reads, not vector-feature reads.
    Conflicting TCF GIS and TIF projections warn.

    **Independently of these optional CRS checks**, reading a TCF with no GIS
    Projection or TIF Projection declaration logs a general warning through the
    standard ``pytuflow`` logger. This happens when the TCF configuration is
    parsed, once after nested includes and any overrides are considered. It also
    happens when ``check_crs=False`` or the validation API is not called. An
    explicitly declared but unreadable projection keeps its existing extraction
    warning instead of being incorrectly labelled as omitted.

    When a selected run has **no active GIS Projection or TIF Projection
    declaration**, validation emits one advisory ``crs`` warning for that run
    referencing the TCF, **even when all of its spatial input CRSs agree**. The
    selected spatial inputs are still compared with the first input having a
    usable CRS. This is a comparison baseline, not a guessed TCF projection.
    If a projection was declared but is invalid or cannot be resolved, the
    existing invalid-projection warning is used instead of duplicating it.
    No missing-projection warning is generated when ``check_crs=False``.

    With direct ``validate_dependencies()``, the missing-TCF-projection warning
    requires either the parsed ``model`` or active command provenance identifying
    a TCF run; an anonymous projection alone cannot establish whether a TCF
    projection was omitted.

    Missing, invalid and different CRS metadata produce ``crs`` findings with
    ``severity="warning"``. They do not affect ``passed`` and are excluded
    from ``BatchValidationResult.issues``. They are returned by
    ``ValidationReport.warnings`` and ``BatchValidationResult.warnings`` with
    the run, owning control file, command and concrete path/layer. Their
    physical status remains ``unresolved`` rather than falsely marked present.
    With the direct ``validate_dependencies()`` API, pass ``model=model`` to
    take its expected CRS from the parsed TCF. Without a model, selected
    spatial sources are compared with one another.

    Raster CRS is read during the same Rasterio header open. GeoPackage CRS
    uses PyTUFLOW's pinned read-only SQLite helper; Shapefile and MapInfo
    metadata uses Pyogrio ``read_info()`` without reading features. Pyogrio
    is already a required dependency of mandatory GeoPandas, so no new
    PyTUFLOW dependency is needed. PROJ compares CRS equivalence, not literal
    WKT text. Inline MapInfo ``MI Projection == CoordSys ...``
    declarations are normalised with PyTUFLOW's existing ``mi_projection()``
    helper before CRS comparison. This requires the native GDAL/OSR Python
    bindings for that particular syntax; if those bindings are unavailable,
    preflight reports an advisory CRS warning instead of falsely accepting
    a reference or failing with an exception. Unsupported/extensionless sources
    may have no identifiable raster or vector role and cannot be certified by
    these metadata checks.

    No grid alignment, resolution suitability, extent, coordinate
    transformation, raster pixel data or vector geometry is inspected.
    The checks do not establish numerical or hydraulic correctness or solver
    compatibility.

    Examples
    --------
    Load a model, collect its dependencies and inspect those references:

    >>> from pathlib import Path
    >>> from pytuflow import TCF, ValidationOptions, validate_dependencies
    >>> model = TCF(Path("path/to/EG00_001.tcf").resolve())
    >>> dependencies = model.collect_file_dependencies([""])
    >>> report = validate_dependencies(
    ...     dependencies, model=model,
    ...     options=ValidationOptions(case_sensitivity=model.config.case_sensitivity),
    ... )
    >>> report.passed
    >>> for finding in report.warnings:
    ...     print(finding.run_index, finding.path, finding.detail)

    For existence-focused inspection, disable both metadata checks:

    >>> options = ValidationOptions(
    ...     case_sensitivity=model.config.case_sensitivity,
    ...     check_raster_metadata=False, check_crs=False,
    ... )
    >>> report = validate_dependencies(dependencies, model=model, options=options)
    """
    policy = options if options is not None else ValidationOptions()
    model_case = getattr(getattr(model, "config", None), "case_sensitivity", None)
    if (
        model_case is not None and policy.case_sensitivity is not None
        and policy.case_sensitivity > model_case
    ):
        raise ValueError(
            "Validation case_sensitivity cannot be more relaxed than the parsed TCF policy"
        )
    # Callers of the public direct API get a fresh cache. Only the batch
    # orchestrator shares a cache between its initial and final passes.
    cache = _invocation if _invocation is not None else _InvocationCache()
    if not projection.runs:
        raise ValueError("At least one run is required for input validation")
    requirements, failures = _requirements(projection)

    def finding(
        item: _Requirement,
        status: ValidationStatus,
        kind: ValidationKind,
        path: Path,
        detail: str = "",
    ) -> ValidationFinding:
        """Construct a finding with source-command attribution."""
        return ValidationFinding(
            item.run_index,
            item.flags,
            status,
            kind,
            path,
            detail,
            (path.stem if item.implicit_gpkg_layer else item.layer)
            if kind == "layer" else (item.layer if kind == "raster_metadata" else None),
            item.origin,
            item.input_uuid,
            item.command_index,
            item.owner_control_file,
            item.database_kind,
            item.path if path != item.path else None,
            item.csv_columns if kind == "csv_header" else None,
        )

    # Gather physical results by *declaration identity*, then emit in
    # original projection/requirement order. Up-front errors must not move a
    # later simulation ahead of a successful earlier simulation.
    by_requirement: dict[int, list[ValidationFinding]] = {
        id(item): [] for item in requirements
    }

    def add(item: _Requirement, result: ValidationFinding) -> None:
        """Associate a finding with its source requirement."""
        by_requirement[id(item)].append(result)

    def ordered_findings() -> tuple[ValidationFinding, ...]:
        """Preserve source and run ordering in the final report."""
        by_run: dict[int, list[ValidationFinding]] = defaultdict(list)
        for item in requirements:
            by_run[item.run_index].extend(by_requirement[id(item)])
        # Incomplete run/activation findings have no attached requirement.
        # Keep them in their original run, after its available source records.
        for error in failures:
            by_run[error.run_index].append(error)
        return tuple(
            item
            for run in projection.runs
            for item in by_run.get(run.index, ())
        )

    # Explicitly disabled inspection is never treated as validation success.
    # In particular, do not scandir directories when file checks
    # were disabled by the caller.
    if not policy.check_files:
        for item in requirements:
            add(
                item,
                finding(item, "unsupported", "file", item.path,
                        "Physical input-file inspection was disabled"),
            )
        return ValidationReport(
            ordered_findings(),
            len(projection.runs), 0, 0, 0, 0,
        )

    literals = {
        _case_key(item, policy.case_sensitivity) for item in requirements
        if not item.unresolved and "<<" not in str(item.path)
    }
    unseen_literals = literals - cache.literal_paths.keys() - cache.literal_failures.keys()
    case_resolved, case_errors, case_scans = _resolve_literal_case_paths(
        unseen_literals,
        case_sensitivity=policy.case_sensitivity,
        maximum_entries=policy.maximum_directory_entries,
    )
    cache.literal_paths.update(case_resolved)
    cache.literal_failures.update(case_errors)
    cache.directories_scanned += case_scans
    case_resolved, case_errors = cache.literal_paths, cache.literal_failures
    scan_count = cache.directories_scanned
    concrete: list[tuple[_Requirement, Path]] = []
    for item in requirements:
        if item.unresolved or "<<" in str(item.path):
            add(item,
                finding(item, "unresolved", "file", item.path, "Unresolved TUFLOW variables")
            )
        elif (key := _case_key(item, policy.case_sensitivity)) in case_errors:
            status, detail = case_errors[key]
            add(item, finding(item, status, "file", item.path, detail))
        else:
            # Each distinct Linux path was resolved through the one bounded
            # shared directory scan above.
            path = case_resolved.get(key, item.path)
            if os.name != "nt" and policy.case_sensitivity is None:
                try:
                    exists = path.exists()
                except OSError as exc:
                    add(item, finding(
                        item, "unresolved", "file", path,
                        f"Cannot inspect input source file: {exc}",
                    ))
                    continue
                if not exists:
                    add(item, finding(
                        item, "unsupported", "file", path,
                        "Linux filename case policy unknown: supply -cs0/-cs1/-cs2/-cs3",
                    ))
                    continue
            concrete.append((item, path))

    gpkg_paths: set[Path] = set()
    csv_requests: dict[Path, set[tuple[str, ...]]] = defaultdict(set)
    raster_requests: dict[Path, set[Optional[str]]] = defaultdict(set)
    vector_requests: dict[Path, set[tuple[Optional[str], bool]]] = defaultdict(set)
    for item, path in concrete:
        if (
            policy.check_gpkg_layers
            and item.layer is not None
            and path.suffix.casefold() == ".gpkg"
        ):
            gpkg_paths.add(path)
        if (
            policy.check_bc_csv_headers
            and item.csv_columns is not None
            and len(item.csv_columns) == 2
            and path.suffix.casefold() == ".csv"
        ):
            csv_requests[path].add(item.csv_columns)
        if (policy.check_raster_metadata or policy.check_crs) and item.requires_raster_metadata_scan:
            raster_requests[path].add(item.layer)
        if policy.check_crs and item.requires_vector_crs_scan:
            vector_requests[path].add((item.layer, item.implicit_gpkg_layer))
    files = {path for _, path in concrete}

    def inspect(path: Path) -> tuple[Path, _Inspection]:
        """Extend the same-invocation file snapshot with newly requested metadata."""
        previous = cache.inspected.get(path)
        if previous is None:
            status, detail = _stat_source(path)
            if status != "present":
                return path, _Inspection(status, detail)
        elif previous.status != "present":
            return path, previous
        else:
            status, detail = previous.status, previous.detail

        layers = previous.layers if previous is not None else ()
        layer_error = previous.layer_error if previous is not None else ""
        if path in gpkg_paths and not (previous and previous.gpkg_examined):
            layers, layer_error = _gpkg_contents(path)

        # The primary pass requests only file status and GPKG layers. All
        # CSV/raster/CRS selections are known together in the final pass, so
        # metadata needs neither a partial-result merge nor selector upgrades.
        csv_records: tuple[tuple[str, ...], ...] = ()
        csv_error = ""
        if path in csv_requests:
            csv_records, csv_error = _csv_records(
                path,
                csv_requests[path],
                lines_limit=policy.maximum_header_lines,
                bytes_limit=policy.maximum_header_bytes,
            )
        raster_results: tuple[tuple[Optional[str], ValidationStatus, str], ...] = ()
        raster_crs: tuple[tuple[Optional[str], Optional[str]], ...] = ()
        subdataset_opens = 0
        if path in raster_requests:
            from ._raster_metadata import inspect_raster_headers

            if policy.check_crs:
                checks, subdataset_opens, crs_by_selector = inspect_raster_headers(
                    path,
                    raster_requests[path],
                    maximum_subdatasets=policy.maximum_raster_subdatasets,
                    include_crs=True,
                )
                raster_crs = tuple(crs_by_selector.items())
            else:
                checks, subdataset_opens = inspect_raster_headers(
                    path,
                    raster_requests[path],
                    maximum_subdatasets=policy.maximum_raster_subdatasets,
                )
            raster_results = tuple(
                (selector, *checks[selector])
                for selector in sorted(
                    checks, key=lambda name: (name is not None, name or "")
                )
            )
        vector_crs: tuple[tuple[tuple[Optional[str], bool], tuple[tuple[Optional[str], Optional[str], str], ...]], ...] = ()
        if path in vector_requests:
            from ._crs_validation import inspect_vector_crs

            vector_crs = tuple(inspect_vector_crs(path, vector_requests[path]).items())

        return path, _Inspection(
            status,
            detail,
            layers,
            layer_error,
            csv_records,
            csv_error,
            bool(path in gpkg_paths or (previous and previous.gpkg_examined)),
            path in csv_requests,
            raster_results=raster_results,
            raster_examined=path in raster_requests,
            raster_subdatasets_opened=subdataset_opens,
            raster_crs=raster_crs,
            vector_crs=vector_crs,
            crs_examined=bool(policy.check_crs and (path in raster_requests or path in vector_requests)),
        )

    ordered = sorted(files)
    if policy.io_workers == 1:
        examined = dict(inspect(path) for path in ordered)
    else:
        with ThreadPoolExecutor(max_workers=policy.io_workers) as executor:
            examined = dict(executor.map(inspect, ordered))
    cache.inspected.update(examined)

    for item, path in concrete:
        if not policy.check_files:
            continue
        info = examined[path]
        add(item, finding(item, info.status, "file", path, info.detail))
        if info.status != "present":
            continue
        if policy.check_raster_metadata and item.requires_raster_metadata_scan:
            metadata = {
                selector: (status, detail)
                for selector, status, detail in info.raster_results
            }
            status, detail = metadata[item.layer]
            add(item, finding(item, status, "raster_metadata", path, detail))
        if (
            policy.check_gpkg_layers and item.layer is not None
            and path.suffix.casefold() == ".gpkg"
        ):
            if info.layer_error:
                add(item,
                    finding(item, "unresolved", "layer", path, info.layer_error)
                )
            else:
                selected_layer = (
                    path.stem if item.implicit_gpkg_layer else item.layer
                )
                status, detail = _layer_status(
                    selected_layer, info.layers, implicit=item.implicit_gpkg_layer
                )
                add(item, finding(item, status, "layer", path, detail))
        if policy.check_bc_csv_headers and (
            item.csv_columns is not None
            or (
                item.secondary_source
                and item.database_kind == "bc"
                and path.suffix.casefold() == ".csv"
            )
        ):
            if item.csv_columns is None:
                if path.suffix.casefold() == ".csv":
                    add(item,
                        finding(
                            item, "unsupported", "csv_header", path,
                            "Parser did not provide BC CSV column requirements",
                        )
                    )
                continue
            if not item.csv_columns:
                continue  # FEWS/nonordinary CSV: no ordinary named selectors.
            if path.suffix.casefold() != ".csv":
                add(item,
                    finding(
                        item, "unsupported", "csv_header", path,
                        "BC column selectors require an ordinary Source CSV",
                    )
                )
            elif len(item.csv_columns) != 2 or any(
                not column.strip() or "<<" in column
                for column in item.csv_columns
            ):
                status, detail = _header_status((), item.csv_columns)
                add(item,
                    finding(item, status, "csv_header", path, detail)
                )
            else:
                header, header_error = _select_csv_header(
                    info.csv_records, item.csv_columns,
                    lines_limit=policy.maximum_header_lines,
                    read_error=info.csv_error,
                )
                if header_error:
                    status, detail = "unresolved", header_error
                else:
                    status, detail = _header_status(
                        header, item.csv_columns
                    )
                add(item,
                    finding(item, status, "csv_header", path, detail)
                )

    # Compare selected spatial inputs only after all physical headers/layers
    # have been checked. The reference is the TCF CRS (when known) or the
    # first selected source with a valid CRS in dependency/run order.
    if policy.check_crs:
        from ._crs_validation import crs_label, parse_crs, same_crs

        candidates: list[
            tuple[_Requirement, Path, Optional[str], Optional[str], str]
        ] = []
        for item, path in concrete:
            info = examined[path]
            if info.status != "present":
                continue
            if item.requires_raster_metadata_scan:
                raster_state = {
                    selector: status
                    for selector, status, _detail in info.raster_results
                }
                # A corrupt header already produces a normal failure when
                # enabled; it must not also produce a misleading CRS mismatch.
                if raster_state.get(item.layer) != "present":
                    # With headers explicitly disabled, an unreadable raster
                    # still cannot provide a trustworthy CRS. Warn rather than
                    # silently declaring its CRS consistent or making the
                    # header problem a blocking issue.
                    if not policy.check_raster_metadata:
                        detail = next((
                            message for selector, _status, message in info.raster_results
                            if selector == item.layer
                        ), "Raster metadata is unavailable")
                        candidates.append((
                            item, path, item.layer, None,
                            f"Cannot inspect raster CRS: {detail}",
                        ))
                    continue
                raster_crs = dict(info.raster_crs)
                candidates.append((
                    item, path, item.layer, raster_crs.get(item.layer),
                    "Raster has no declared CRS",
                ))
            elif item.requires_vector_crs_scan:
                layer_results = dict(info.vector_crs)
                for layer, raw_crs, detail in layer_results.get(
                    (item.layer, item.implicit_gpkg_layer), ()
                ):
                    if "was not found" in detail:
                        continue  # Existing layer validation reports this.
                    candidates.append((
                        item, path, layer, raw_crs,
                        detail or "Vector layer has no declared CRS",
                    ))

        def projection_role(name: str) -> Optional[str]:
            """Classify selected projection declarations, excluding check commands."""
            name = name.upper()
            if "PROJECTION" not in name or "CHECK" in name:
                return None
            return "tif" if "TIF" in name else "gis"

        # Resolved dependency records already contain the active source paths,
        # selectors and source order for each run. Reuse their inspected CRS;
        # model.config alone is not scenario-specific (it scans all scopes).
        source_projections = {
            (item.run_index, item.command_index): value
            for item, _path, _layer, value, _error in candidates
            if projection_role(item.origin) is not None
        }
        references: dict[int, tuple[Optional[CRS], str]] = {}
        parsed_cache: dict[str, tuple[Optional[CRS], Optional[str]]] = {}
        label_cache: dict[int, str] = {}
        compared_cache: dict[tuple[int, int], bool] = {}

        def label(value: CRS) -> str:
            """Avoid repeated PROJ authority lookups for shared run references."""
            if id(value) not in label_cache:
                label_cache[id(value)] = crs_label(value)
            return label_cache[id(value)]

        def equivalent(left: CRS, right: CRS) -> bool:
            """Reuse each semantic comparison across all selected simulations."""
            key = id(left), id(right)
            if key not in compared_cache:
                compared_cache[key] = same_crs(left, right)
            return compared_cache[key]

        def parsed_crs(value: str) -> tuple[Optional[CRS], Optional[str]]:
            """Parse each source/reference definition once for this invocation."""
            if value not in parsed_cache:
                try:
                    parsed_cache[value] = (parse_crs(value), None)
                except (TypeError, ValueError) as exc:
                    parsed_cache[value] = (None, str(exc))
            return parsed_cache[value]

        for run in projection.runs:
            if run.error is not None:
                continue
            declared: dict[str, Optional[str]] = {}
            for command in run.ordered_inputs:
                role = projection_role(command.command_name)
                if role is None:
                    continue
                if command.reference_count:
                    value = source_projections.get((run.index, command.command_index))
                else:
                    # Inline authority/WKT declarations have no physical source.
                    # Unexpanded or invalid values remain advisory parse failures.
                    value = command.command_text.partition("==")[2].split("!", 1)[0].strip()
                declared[role] = value
            if not run.ordered_inputs and model is not None:
                # Direct projections without command records can only supply a
                # model-level reference. Full batch inventories use active commands.
                declared = {
                    "gis": getattr(model.config, "projection_wkt", "") or None,
                    "tif": getattr(model.config, "tif_projection", "") or None,
                }
                declared = {role: value for role, value in declared.items() if value}

            def warn_reference(detail: str) -> None:
                failures.append(
                    ValidationFinding(
                        run.index,
                        run.flags,
                        "unresolved",
                        "crs",
                        getattr(model, "fpath", None),
                        detail,
                        origin="TCF Projection",
                        severity="warning",
                    )
                )

            gis_raw, tif_raw = declared.get("gis"), declared.get("tif")
            raw = gis_raw or tif_raw
            reference, description = None, ""
            if raw:
                reference, error = parsed_crs(raw)
                if error:
                    warn_reference(f"Cannot interpret TCF projection: {error}")
                elif reference is not None:
                    description = f"TCF projection {label(reference)}"
            elif declared:
                warn_reference(
                    "A TCF projection was declared but its CRS could not be resolved; "
                    "checking selected spatial inputs against one another instead"
                )
            elif model is not None or run.ordered_inputs:
                # The selected run has no active projection declaration. This
                # remains a warning even when all selected input CRSs agree:
                # agreement is not a substitute for a TCF-defined CRS.
                warn_reference(
                    "No GIS Projection or TIF Projection is defined in the TCF "
                    "for this run; comparing selected spatial input CRSs where possible"
                )
            if gis_raw and tif_raw:
                gis_crs, _gis_error = parsed_crs(gis_raw)
                tif_crs, tif_error = parsed_crs(tif_raw)
                if tif_error and raw != tif_raw:
                    warn_reference(f"Cannot interpret TCF TIF projection: {tif_error}")
                if gis_crs is not None and tif_crs is not None and not equivalent(gis_crs, tif_crs):
                    warn_reference(
                        f"TCF GIS projection {label(gis_crs)} and TIF projection {label(tif_crs)} differ"
                    )
            references[run.index] = reference, description

        parsed: list[tuple[_Requirement, Path, Optional[str], Optional[CRS], str]] = []
        # A shared source can occur in thousands of selected runs. Parse any
        # identical CRS definition once per validation invocation, without a
        # persistent cache that could become stale after a model edit.
        for item, path, layer, value, error in candidates:
            if projection_role(item.origin) is not None:
                continue
            crs = None
            if value:
                crs, parse_error = parsed_crs(value)
                if parse_error:
                    error = f"Cannot interpret input CRS: {parse_error}"
            parsed.append((item, path, layer, crs, error))

        # With no usable projection, choose a baseline within each simulation;
        # unrelated scenarios must not establish one another's expected CRS.
        for item, path, layer, crs, _error in parsed:
            if references[item.run_index][0] is None and crs is not None:
                references[item.run_index] = (
                    crs,
                    f"selected input {path}" + (f" >> {layer}" if layer else "") + f" ({label(crs)})",
                )

        for item, path, layer, crs, detail in parsed:
            reference, reference_description = references[item.run_index]
            if crs is None:
                detail = (
                    f"{detail}; cannot confirm consistency with "
                    f"{reference_description or 'other spatial inputs'}"
                )
            elif reference is not None:
                if equivalent(crs, reference):
                    continue
                detail = (
                    f"Input CRS {label(crs)} differs from "
                    f"{reference_description}"
                )
            else:
                continue
            add(item, replace(
                finding(item, "unresolved", "crs", path, detail),
                layer=layer, severity="warning",
            ))

    return ValidationReport(
        ordered_findings(),
        len(projection.runs),
        len(examined),
        sum(result.gpkg_examined for result in examined.values()),
        sum(result.csv_examined for result in examined.values()),
        scan_count,
        sum(result.raster_examined for result in examined.values()),
        sum(result.raster_subdatasets_opened for result in examined.values()),
        sum(result.crs_examined for result in examined.values()),
    )
