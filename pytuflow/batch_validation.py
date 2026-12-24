"""Explicit batch dependency collection and physical input validation for TUFLOW.

This module is the orchestration boundary; ordinary TCF parsing, Context and
single-run semantics remain unchanged. A batch uses one parsed TCF and the
existing immutable fragment collector before checking distinct physical files,
GeoPackage layers, optional raster headers and BC CSV headers. It never launches TUFLOW.

Pass actual scheduled flags rather than generating a Cartesian product from
scenario/event names. Syntactic collection alone never opens physical inputs;
the separate validation phase is explicitly requested here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from os import PathLike
from time import perf_counter
from typing import Optional, TYPE_CHECKING, Union

from ._compat import DATACLASS_SLOTS
from .validation import (
    ValidationFinding,
    ValidationOptions,
    ValidationReport,
    validate_dependencies,
    _InvocationCache,
)
from .validation_links import extend_gis_dependencies, pending_physical_projection

if TYPE_CHECKING:
    from ._tmf.cf.tcf import TCF
    from ._tmf.fragment_dependencies import FragmentBatchResult


@dataclass(frozen=True, **DATACLASS_SLOTS)
class BatchValidationResult:
    """Contains the result of validating the inputs of a batch of runs.

    Holds the file dependencies that were collected for each run, the :class:`~pytuflow.ValidationReport` produced by
    checking them, and timing and count information about the work done. The ``passed`` attribute is a high-level switch
    for whether the whole batch passed. For convenience, the checks that did not pass are also available as ``issues``
    (those that cause validation to fail) and ``warnings`` (those that do not). These are the same as the attributes of
    the same name in the :class:`~pytuflow.ValidationReport` instance found on the ``validation`` attribute.

    Attributes
    ----------
    dependencies : FragmentBatchResult
        The file dependencies collected for each run, as returned by
        :meth:`TCF.collect_file_dependencies() <pytuflow.TCF.collect_file_dependencies>`. This records what the
        runs reference, not whether those files passed validation. Validation is not applied to it, so it is
        unchanged by the checks.
    validation : ValidationReport
        The findings from checking the collected dependencies, including any linked sources discovered in GIS
        attributes.
    parse_seconds : float
        Time taken, in seconds, to load the TCF, or to accept an already parsed model.
    collection_seconds : float
        Time taken, in seconds, to collect the file dependencies of the runs.
    inspection_seconds : float
        Time taken, in seconds, to validate the dependencies and discover GIS-linked sources.
    gis_sources_added : int
        Number of additional input files found by reading the attributes of GIS layers.
    gis_files_scanned : int
        Number of GIS files and layers inspected to discover linked sources.
    passed : bool
        ``True`` if the dependencies of every run could be collected and ``validation.passed`` is ``True``.
    issues : tuple[ValidationFinding, ...]
        The :class:`~pytuflow.ValidationFinding` instances which did not pass and have a
        :attr:`ValidationFinding.severity <pytuflow.ValidationFinding.severity>` of ``'error'``, in the original
        run and requirement order. Equal to ``validation.issues``.
    warnings : tuple[ValidationFinding, ...]
        The :class:`~pytuflow.ValidationFinding` instances which did not pass and have a
        :attr:`ValidationFinding.severity <pytuflow.ValidationFinding.severity>` of ``'warning'``, in the original
        run and requirement order. Equal to ``validation.warnings``.
    """

    dependencies: FragmentBatchResult
    validation: ValidationReport
    parse_seconds: float
    collection_seconds: float
    inspection_seconds: float
    gis_sources_added: int = 0
    gis_files_scanned: int = 0

    @property
    def passed(self) -> bool:
        return self.dependencies.passed and self.validation.passed

    @property
    def warnings(self) -> tuple[ValidationFinding, ...]:
        return self.validation.warnings

    @property
    def issues(self) -> tuple[ValidationFinding, ...]:
        return self.validation.issues


def validate_batch_inputs(
    model: Union[TCF, str, PathLike[str]],
    run_flags: Iterable[Union[str, dict[str, str]]],
    *,
    options: Optional[ValidationOptions] = None,
) -> BatchValidationResult:
    r"""Check all syntactic references and selected physical inputs for runs.

    Pass the actual flags for the planned simulations. The validator does
    not generate scenario/event combinations, execute TUFLOW or modify the
    model. Each finding is attributed to its run and owning command.

    Parameters
    ----------
    model : TCF or str or os.PathLike
        A parsed TCF instance or the path to a TUFLOW control file.
        Relative paths are anchored to the working directory at model load.
        Passing a parsed model avoids reopening its control files.
    run_flags : iterable of str or dict of str to str
        Actual scheduled scenario/event selections, in order. Strings use
        TUFLOW command-line flags; dictionaries map flag names such as
        "s1" and "e1" to values. Use an empty string for a run with no
        scenario/event selections. At least one run is required.
    options : ValidationOptions, optional
        Physical checks and resource limits. If omitted, file existence,
        GeoPackage layers, ordinary BC CSV headers, raster metadata and CRS
        are checked. The parsed TCF's filename-case policy is inherited.
        If supplied, the options are used as configured; a specified case
        policy must match that of an already loaded model.

    Returns
    -------
    BatchValidationResult
        Immutable original dependency inventory, physical findings and
        inspection statistics. Use passed for the overall result, issues
        for failures, and warnings for advisory CRS diagnostics.

    Raises
    ------
    FileNotFoundError
        If the specified TCF was not loaded.
    ValueError
        If the model is empty and unnamed, the batch has no runs, or an
        explicit filename-case policy conflicts with the loaded model.

    See Also
    --------
    validate_dependencies : Direct physical inspection of an existing projection.
    TCF.collect_file_dependencies : Syntactic dependency collection.
    ValidationOptions : Inspection options and resource limits.

    Notes
    -----
    The batch validator first checks primary files and GIS layers to discover
    attribute-linked sources, then checks raster headers, CSV selectors and CRS
    metadata **only in its final physical pass**. A short-lived invocation cache
    reuses primary file-status, case-resolution and selected GeoPackage
    layer findings in the final pass. Newly discovered files and new metadata
    requests are still inspected. The cache is discarded on return; a subsequent
    validation rechecks edited sources. File and directory counters describe
    deduplicated inspection work across both physical passes.

    The initial TCF load parses control files and may read input databases.
    The subsequent dependency collection does not physically inspect source
    files or GIS attributes. Raster and CRS checks are independent and on
    by default; see :func:`~pytuflow.validate_dependencies` for supported
    raster formats, NetCDF selectors, CRS warnings and limitations.

    **GIS-linked source selection**

    Named ``1d_bc`` HT, HQ, QT and QH features select the corresponding active BC
    database rows using their third (Name) attribute. Only selected source files and
    CSV selectors are inspected; unrelated database rows are not required inputs.
    The 1D HQ ``Name=slope=<positive finite number>`` form generates its curve
    internally and does not name a database row. A legacy 1D ``T`` Flags value ignores
    the feature. Unsupported 1D boundary types, absent Names and malformed slopes
    remain unresolved; the 2D BC schema and automatic HQ rules are unchanged.

    ``Read GIS RF Triangle`` (and its MI/MID/ROWCOL read aliases) supplies rainfall
    triangulation geometry. TUFLOW does not use its attributes, so blank Name values
    are valid and do not trigger a BC lookup. The required triangle file, companion
    files and any selected GeoPackage layer are still checked. Rainfall point
    commands retain their ordinary named BC source and CSV/header validation.
    These semantics follow `TUFLOW 1D boundaries, Tables 8.3 and 8.4
    <https://docs.tuflow.com/classic-hpc/manual/2026.3/07-Boundaries-and-Initial-Conditions.html>`_
    and the `official rainfall control examples
    <https://wiki.tuflow.com/TUFLOW_Rainfall_Control_File_Examples>`_.

    Validation checks the existence of selected input files, GIS layers,
    recognised attribute-linked sources and supported CSV column selectors.
    It deduplicates physical checks while retaining results for each requested
    run and source command. Unsupported GIS schemas or inputs that cannot be
    safely resolved are reported rather than accepted. Inline ``Read File``
    declarations remain required inputs even if they expand to no commands or
    the included TRD is deleted after the model is loaded.

    Unknown GIS feature schemas fail closed. Shapefile and MapInfo companion
    files and selected GeoPackage layers are checked where applicable.
    This preflight cannot guarantee raster-content validity, hydraulic
    correctness or solver compatibility.

    Examples
    --------
    Check a batch of planned scenario/event selections for your model:

    >>> from pathlib import Path
    >>> from pytuflow import TCF, validate_batch_inputs
    >>> model = TCF(Path("runs/model.tcf"))
    >>> run_flags = ["-s1 Existing -e1 Q10", "-s1 Proposed -e1 Q100"]
    >>> result = validate_batch_inputs(model, run_flags)
    >>> for issue in result.issues:
    ...     print(issue.run_index, issue.status, issue.path, issue.detail)

    Supply a filename directly and use structured flags if preferred:

    >>> from pytuflow import ValidationOptions
    >>> options = ValidationOptions(
    ...     check_bc_csv_headers=True, io_workers=4,
    ...     maximum_directory_entries=50_000,
    ... )
    >>> result = validate_batch_inputs(
    ...     Path("runs/model.tcf"),
    ...     [{"s1": "Existing", "e1": "Q10"}], options=options,
    ... )
    >>> result.validation.run_count
    1
    """
    from ._tmf.cf.tcf import TCF

    started = perf_counter()
    if isinstance(model, TCF):
        tcf = model
    else:
        # TUFLOW -cs policy must be applied while loading control files too.
        case = options.case_sensitivity if options is not None else None
        tcf = TCF(model, case_sensitivity=case)
    parse_seconds = perf_counter() - started

    # A TCF referring to a missing control file can remain unloaded rather
    # than raise immediately. Never certify its empty dependency inventory.
    if getattr(tcf, "fpath", None) is not None and not tcf.loaded:
        raise FileNotFoundError(f"TUFLOW control file was not loaded: {tcf.fpath}")
    if getattr(tcf, "fpath", None) is None and not tuple(tcf.inputs):
        raise ValueError("Cannot validate an empty, unnamed TUFLOW model")

    policy = getattr(tcf.config, "case_sensitivity", None)
    if options is None:
        options = ValidationOptions(
            check_files=True,
            check_gpkg_layers=True,
            check_bc_csv_headers=True,
            case_sensitivity=policy,
        )
    elif options.case_sensitivity is None:
        # Do not silently use Linux's unknown case policy if the model has an
        # explicit TUFLOW case policy. Preserve every other requested option.
        options = replace(options, case_sensitivity=policy)
    elif policy is not None and options.case_sensitivity != policy:
        raise ValueError(
            "Validation case_sensitivity must match the parsed TCF policy"
        )

    started = perf_counter()
    # Retain structured values for linked validation; display flags are lossy
    # when dictionary values contain whitespace. Consume generators only once.
    flags = tuple(dict(item) if isinstance(item, dict) else item for item in run_flags)
    dependencies = tcf.collect_file_dependencies(flags)
    collection_seconds = perf_counter() - started

    started = perf_counter()
    # First confirm primary physical sources and GeoPackage layers. GIS
    # attribute tables must not be opened for nonexistent or unresolved files.
    # Raster headers belong exclusively to the final checked projection: opening
    # them in both passes would duplicate work for every linked-GIS batch.
    initial = pending_physical_projection(dependencies)
    # Initial inspection only needs file availability and GIS layer selection.
    # Postpone BC headers as well as raster/CRS metadata until after linked
    # sources are known, then reuse initial file/layer results by path.
    shared = _InvocationCache()
    primary_options = replace(
        options,
        check_bc_csv_headers=False,
        check_raster_metadata=False,
        check_crs=False,
    )
    primary_report = validate_dependencies(
        initial, options=primary_options, model=tcf, _invocation=shared,
    )
    discovered = extend_gis_dependencies(dependencies, primary_report, tcf, flags)
    # The private checked projection contains only GIS-selected BC/curve rows.
    # An unchanged syntactic run inventory is still exposed separately.
    report = (
        validate_dependencies(
            discovered.projection, options=options, model=tcf,
            _invocation=shared,
        )
        if (discovered.projection.runs != initial.runs
            or options.check_raster_metadata or options.check_crs
            or options.check_bc_csv_headers)
        else primary_report
    )
    if discovered.findings:
        by_run: dict[int, list[ValidationFinding]] = {}
        for finding in (*report.findings, *discovered.findings):
            by_run.setdefault(finding.run_index, []).append(finding)
        report = replace(
            report,
            findings=tuple(
                finding
                for run in dependencies.runs
                for finding in by_run.get(run.index, ())
            ),
        )
    inspection_seconds = perf_counter() - started

    return BatchValidationResult(
        dependencies, report,
        parse_seconds, collection_seconds, inspection_seconds,
        discovered.linked_sources, discovered.gis_files_scanned,
    )
