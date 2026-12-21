from __future__ import annotations

import dataclasses
import typing
from pathlib import Path
from dataclasses import dataclass, field
import re
import platform
import logging

from .options import CaseSensitivity, FileResolution, parse_case_sensitivity
from .event import EventDatabase
from .tfpathlib import TuflowPath
from .gis import GisFormat

if typing.TYPE_CHECKING:
    from .parsers.command import Command, EventCommand


logger = logging.getLogger('pytuflow')



logger = logging.getLogger('pytuflow')


def set_prefer_gdal(value: bool):
    """Set whether to prefer GDAL or other Python libraries for GIS operations.

    For example, if set to False, geopandas using pyogrio will be preferred over GDAL for reading vector files.
    If geopandas is not found, then GDAL will be used as a fallback.

    Parameters
    ----------
    value : bool
        Whether to prefer GDAL for GIS operations.
    """
    from .gis import _set_prefer_gdal
    from .tfpathlib import set_prefer_gdal
    _set_prefer_gdal(value)
    set_prefer_gdal(value)


def get_cache_dir() -> str:
    """Return the cache directory for this package."""
    return str(Path.home() / '.tuflow_model_files')


def _case_policy_file(value: typing.Union[str, Path], control_file: Path, case_sensitivity: CaseSensitivity) -> Path:
    """Resolve a reference relative to the calling control file under TUFLOW -cs.

    Missing inputs remain lexical. Linux directory components remain strict.
    """
    filename = TuflowPath.init_case_policy_path(value, control_file.parent, case_sensitivity)
    return control_file.parent / filename


@dataclasses.dataclass
class _ParseContext:
    """Mutable accumulator used exclusively during :meth:`TCFConfig.read_tcf`.

    All three parsing passes write into this object instead of the published
    ``TCFConfig`` instance, so ``TCFConfig`` fields are only updated once —
    atomically — after all passes (and any override) have completed.

    ``_ParseContext`` exposes the same attribute interface that
    ``Command``/``TuflowLine``/``TuflowValueExpander`` read from a settings
    object, so it can be passed as *config* to :func:`get_commands` and to
    :func:`from_config` without any special-casing.

    ``variables`` is intentionally passed by reference when seeding the
    context so that variable definitions accumulate and are immediately visible
    to later commands within the same pass.
    """
    tcf: Path = dataclasses.field(default_factory=TuflowPath)
    control_file: Path = dataclasses.field(default_factory=TuflowPath)
    spatial_database: Path = dataclasses.field(default_factory=TuflowPath)
    spatial_database_tcf: Path = dataclasses.field(default_factory=TuflowPath)
    projection_wkt: str = ''
    tif_projection: str = ''
    # Track declarations separately from resolved WKT. A malformed projection
    # already produces its own extraction warning and is not an omitted command.
    _projection_declared: bool = False
    root_folder: Path = dataclasses.field(default_factory=TuflowPath)
    output_folder: Path = dataclasses.field(default_factory=TuflowPath)
    output_zones: list = dataclasses.field(default_factory=list)
    wildcards: list = dataclasses.field(default_factory=list)
    variables: dict = dataclasses.field(default_factory=dict)
    scenarios: list = dataclasses.field(default_factory=list)
    event_db: EventDatabase = dataclasses.field(default_factory=EventDatabase)
    errors: bool = False
    warning: bool = False
    model_name: str = ''
    gis_format: GisFormat = GisFormat.MIF
    grid_format: GisFormat = GisFormat.TIF
    time_format: str = 'HOURS'
    check_file_prefix_1d: str = ''
    check_file_prefix_2d: str = ''
    file_resolution: FileResolution = FileResolution.EAGER
    case_sensitivity: CaseSensitivity = CaseSensitivity.STRICT

    def set_spatial_database(self, value: typing.Union[str, Path, None],
                             control_file: typing.Optional[Path] = None):
        """Resolve the spatial database relative to its owning input file."""
        value = str(value)
        if value.upper() == 'TCF':
            self.spatial_database = self.spatial_database_tcf
        elif value.upper() == 'NONE':
            self.spatial_database = TuflowPath()
            self.spatial_database_tcf = TuflowPath()
        else:
            owner = control_file if control_file is not None else self.control_file
            self.spatial_database = _case_policy_file(value, owner, self.case_sensitivity)

        if self.control_file.suffix.upper() == '.TCF':
            self.spatial_database_tcf = self.spatial_database


@dataclass
class _FVParseContext(_ParseContext):
    wq_model_directories: list = field(default_factory=list)


@dataclass
class TCFConfig:
    """Config class for parsing TUFLOW model files. Collects various settings from the TCF file in an initial
    pass of the TCF that can be passed into the TUFLOW model file parser e.g., variables, GIS projection, etc.

    This class also holds the current global settings defined in the TCF that can change depending on the cursor
    position in the TCF. An example of this is the spatial database which can be changed in the TCF which will
    affect the parsing of later control files.
    """
    ISODATE_FORMAT: typing.ClassVar[str] = ''  # will use standard library datetime parsing, so no fixed format string

    tcf: str | Path | None = TuflowPath()
    control_file: Path = TuflowPath()
    spatial_database: Path = field(default_factory=TuflowPath, repr=False)
    spatial_database_tcf: Path = field(default_factory=TuflowPath, repr=False)
    projection_wkt: str = field(default='', repr=False)
    tif_projection: str = field(default='', repr=False)
    root_folder: Path = field(default_factory=TuflowPath, repr=False)
    output_folder: Path = field(default_factory=TuflowPath, repr=False)
    output_zones: list = field(default_factory=list, repr=False)
    wildcards: list = field(default_factory=list, repr=False)
    variables: dict | typing.Callable[[str], str] = field(default_factory=dict)
    scenarios: list = field(default_factory=list)
    event_db: EventDatabase = field(default_factory=EventDatabase)
    errors: bool = field(default=False, repr=False)
    warning: bool = field(default=False, repr=False)
    model_name: str = ''
    gis_format: GisFormat = GisFormat.MIF
    grid_format: GisFormat = GisFormat.TIF
    time_format: str = field(default='HOURS', repr=False)   
    check_file_prefix_1d: str = field(default='', repr=False)
    check_file_prefix_2d: str = field(default='', repr=False)
    file_resolution: FileResolution = field(default=FileResolution.EAGER, repr=False)
    case_sensitivity: CaseSensitivity = field(default=CaseSensitivity.STRICT, repr=False)
    init_from_tcf: bool = field(default=True, repr=False)

    def __post_init__(self):
        self.case_sensitivity = parse_case_sensitivity(self.case_sensitivity)
        try:
            self.file_resolution = FileResolution(self.file_resolution)
        except ValueError as exc:
            raise ValueError('file_resolution must be eager or deferred') from exc
        if not self.wildcards:
            self.wildcards = [r'(<<.{1,}?>>)']
        self.tcf = TuflowPath(self.tcf) if self.tcf else TuflowPath()  # ensure tcf is a TuflowPath object
        if self.tcf != TuflowPath() and self.init_from_tcf:
            self.tcf = TuflowPath.init_case_policy_path(self.tcf, Path.cwd(), self.case_sensitivity)
            self.model_name = self.get_model_name(self.tcf)
            self.read_tcf()

    def __bool__(self):
        return self.tcf != Path()    

    @staticmethod
    def get_model_name(tcf):
        """Extract the model name from the tcf minus all the wildcards."""
        p1 = r'[_\s]?~[es]\d?~'
        p2 = r'~[es]\d?~[_\s]?'
        m1 = re.sub(p1, '', tcf.name, flags=re.IGNORECASE)
        m2 = re.sub(p2, '', tcf.name, flags=re.IGNORECASE)
        if m1.count('_') != m2.count('_'):
            model_name = m1 if m1.count('_') > m2.count('_') else m2
        else:
            model_name = m1

        if model_name[-1] == '_':
            model_name = model_name[:-1]

        return str(Path(model_name).with_suffix(''))

    def read_tcf(self):
        """Routine to make an initial read of the TCF to extract some settings.

        All three passes write into a private :class:`_ParseContext` rather
        than ``self`` directly.  ``self`` is only updated once all passes (and
        any ``_TUFLOW_Override``) have finished, so the published
        ``TCFConfig`` is never seen in a partially-initialised state.
        """
        ctx =self._parse_context_class()(
            tcf=self.tcf,
            control_file=self.tcf,
            # Seed with any values already set on self (e.g. by callers who
            # pre-populated variables before constructing the TCFConfig).
            variables=dict(self.variables),
            wildcards=list(self.wildcards),
            model_name=self.model_name,
            case_sensitivity=self.case_sensitivity,
        )
        ctx = self._run_tcf_passes(ctx)
        self._apply_context(ctx)
        # A missing model projection is a flaw in the input control file,
        # regardless of whether the caller subsequently requests CRS checks.
        # Issue this once after includes and overrides have been parsed.
        if (
            not isinstance(ctx, _FVParseContext)
            and not ctx._projection_declared
            and ctx.tcf.is_file()
        ):
            logger.warning(
                "TCF %s does not define a GIS Projection or TIF Projection.",
                ctx.tcf,
            )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _parse_context_class(self):
        return _ParseContext
    
    def _parser(self):
        """Return the appropriate parser function for this config class."""
        from .parsers.non_recursive_basic_parser import get_commands
        return get_commands

    def _run_tcf_passes(self, ctx: _ParseContext, *, include_override: bool = True) -> _ParseContext:
        """Run all three parsing passes on *ctx* and return the final context.

        If a ``_TUFLOW_Override`` file is found, an override context is seeded
        from the accumulated *ctx* and the passes are run once on that file,
        with further implicit override discovery disabled.
        The override context (which includes all accumulated state from both
        the base TCF and the override) is then returned in place of *ctx*.
        """
        from .inp.event import EventInput
        from .parsers.command import EventCommand

        # Pass 1 — variable definitions
        self.read_file_for_variables(ctx.control_file, ctx)
        ctx.set_spatial_database(None)

        # Pass 2 — event database
        event_text, event_name = self.read_file_for_event_db(ctx.control_file, ctx)
        if event_name and event_text:
            inp = EventInput(None, EventCommand(f'BC Event Source == {event_text} | {event_name}', ctx))
            ctx.event_db.inputs.append(inp)
        ctx.set_spatial_database(None)

        # Pass 3 — projection, formats, zones, wildcards
        self.read_file_for_config(ctx.control_file, ctx)
        ctx.set_spatial_database(None)

        # Optional _TUFLOW_Override
        tcf_override = self.tuflow_override(ctx.tcf) if include_override else None
        if tcf_override:
            # Seed the override context from the fully accumulated base state.
            # Retain accumulated variables and event definitions while parsing
            # the override relative to its own control-file path.
            override_ctx = _copy_parse_context(ctx)
            override_ctx.control_file = tcf_override
            ctx = self._run_tcf_passes(override_ctx, include_override=False)
            # Keep the model identity and default relative-path base at the
            # original TCF, rather than publishing the override as the model.
            ctx.control_file = self.tcf

        return ctx

    def _apply_context(self, ctx: _ParseContext):
        """Publish all accumulated parse results to *self* in one dict update.

        Using ``self.__dict__.update`` collapses the 16 individual attribute
        stores into a single C-level dict update, reducing the window during
        which another thread could observe a partially-initialised instance.
        """
        kwargs = {
            field: (getattr(ctx, field) if field in ['variables', 'event_db'] else (getattr(ctx, field).copy() if isinstance(getattr(ctx, field), (list, dict)) else getattr(ctx, field))) for field in _TCF_CONFIG_FIELDS
        }
        self.__dict__.update(kwargs)

    # ------------------------------------------------------------------
    # Parsing passes  (accept an explicit ctx so they do not mutate self)
    # ------------------------------------------------------------------

    def read_file_for_variables(self, control_file: Path, ctx: _ParseContext):
        """Search for variable definitions in *control_file* and any Read File
        inclusions, accumulating results into *ctx*."""
        from .parsers.non_recursive_basic_parser import get_commands
        for command in get_commands(control_file, ctx):
            if command.is_read_file() and not command.in_scenario_block():
                self.read_file_for_variables(_case_policy_file(command.value, control_file, ctx.case_sensitivity), ctx)
            elif command.is_set_variable() and not command.in_scenario_block():
                var_name, var_val = command.parse_variable()
                ctx.variables[var_name] = var_val

    def read_file_for_event_db(self, control_file: Path, ctx: _ParseContext) -> tuple[str, str]:
        """Scan *control_file* for event definitions, accumulating results into
        *ctx*.

        Returns
        -------
        tuple[str, str]
            ``(event_text, event_name)`` — the values of any top-level
            ``BC Event Text`` / ``BC Event Name`` commands found outside a
            ``Define Event`` block (consumed by the caller to create a
            synthetic ``BC Event Source`` entry).
        """
        from .parsers.non_recursive_basic_parser import get_commands
        from .parsers.command import EventCommand
        from .cf.tef import TEF
        from .inp.event import EventInput
        event_text = ''
        event_name = ''
        for command in get_commands(control_file, ctx):
            if command.is_read_file() and not command.in_scenario_block():
                child_et, child_en = self.read_file_for_event_db(_case_policy_file(command.value, control_file, ctx.case_sensitivity), ctx)
                # last non-empty value wins, matching the original accumulation behaviour
                if child_en:
                    event_name = child_en
                if child_et:
                    event_text = child_et
            elif command.is_event_file():
                event_file = _case_policy_file(command.value, control_file, ctx.case_sensitivity)
                ctx.event_db.update(TEF.parse_event_file(event_file, ctx))
            elif command.is_event_source():
                event_command = EventCommand.from_command(command)
                inp = EventInput(None, event_command)
                ctx.event_db.inputs.append(inp)
                if inp.event_name:
                    if inp.event_name not in ctx.event_db:
                        ctx.event_db[inp.event_name] = {inp.event_var: inp.event_value}
                    else:
                        ctx.event_db[inp.event_name][inp.event_var] = inp.event_value
            elif command.is_bc_event_name():
                event_name = command.value
            elif command.is_bc_event_text():
                event_text = command.value
        return event_text, event_name

    def set_spatial_database(self, value: str | Path | None):
        """Apply a spatial database reference under the model filename policy."""
        value = str(value)
        if value.upper() == 'TCF':
            self.spatial_database = self.spatial_database_tcf
        elif value.upper() == 'NONE':
            self.spatial_database = TuflowPath()
            self.spatial_database_tcf = TuflowPath()
        else:
            self.spatial_database = _case_policy_file(value, self.control_file, self.case_sensitivity)

        if self.control_file.suffix.upper() == '.TCF':
            self.spatial_database_tcf = self.spatial_database

    @staticmethod
    def tuflow_override(tcf: Path) -> Path | None:
        if tcf.stem.lower().startswith('_tuflow_override'):
            return None
        comp_name = platform.node()
        tcf_override = tcf.parent / f'_TUFLOW_Override_{comp_name}.tcf'
        if tcf_override.exists():
            return tcf_override
        tcf_override = tcf.parent / f'_TUFLOW_Override.tcf'
        if tcf_override.exists():
            return tcf_override
        return None
    
    def _process_command(self, control_file: Path, command: 'Command', event_command: 'EventCommand', ctx: _ParseContext) -> bool:
        return False  # for overriding in subclasses without copy-pasting the entire method

    def read_file_for_config(self, control_file: Path, ctx: _ParseContext):
        """Scan *control_file* for projection, format, zone, and wildcard
        settings, accumulating results into *ctx*."""
        from .parsers.command import EventCommand
        from .parsers.non_recursive_basic_parser import get_commands
        from .gis import ogr_projection, gdal_projection, GisFormat

        gis_format = {'GPKG': GisFormat.GPKG, 'SHP': GisFormat.SHP, 'ASC': GisFormat.ASC,
                      'TIF': GisFormat.TIF, 'FLT': GisFormat.FLT, 'NC': GisFormat.NC,
                      'MIF': GisFormat.MIF}
        for command in self._parser()(control_file, ctx):
            event_command = EventCommand(command.original_text, ctx)

            # for overriding in subclasses without copy-pasting the entire method
            if self._process_command(control_file, command, event_command, ctx):
                continue

            # spatial database
            if command.is_spatial_database_command():
                ctx.set_spatial_database(command.value, control_file=control_file)
            # projection
            elif command.is_read_projection():
                ctx._projection_declared = True
                try:
                    ctx.projection_wkt = ogr_projection(command.value_expanded_path or command.value)
                except (ImportError, FileNotFoundError, RuntimeError) as e:
                    logger.warning(f'Error extracting projection "{command}": {e}')
                    continue
            # tif projection
            elif command.is_tif_projection():
                ctx._projection_declared = True
                try:
                    ctx.tif_projection = gdal_projection(command.value_expanded_path or command.value)
                except (ImportError, FileNotFoundError, RuntimeError) as e:
                    logger.warning(f'Error extracting projection "{command}": {e}')
                    continue
            # gis format
            elif command.is_gis_format():
                ctx.gis_format = gis_format.get(command.value.upper(), GisFormat.Unknown)
            # grid format
            elif command.is_grid_format():
                ctx.grid_format = gis_format.get(command.value.upper(), GisFormat.Unknown)
            # time format
            elif command.is_time_format_command():
                if command.value.upper() in ['HOURS', 'ISODATE']:
                    ctx.time_format = command.value.upper()
                else:
                    logger.warning(f'Unrecognised time format "{command.value}" in {ctx.control_file} - ignoring')
            # event source
            elif event_command.is_event_source():
                event_wildcard, _ = event_command.get_event_source()
                if event_wildcard is not None and re.escape(event_wildcard) not in ctx.wildcards:
                    ctx.wildcards.append(re.escape(event_wildcard))
            # output zones
            elif command.is_output_zone():
                ctx.output_zones.extend(command.specified_output_zones())
            # read file / event file
            elif command.is_read_file() or command.is_event_file():
                self.read_file_for_config(_case_policy_file(command.value, control_file, ctx.case_sensitivity), ctx)

@dataclass
class FVCConfig(TCFConfig):
    """Config class for parsing FVC files. Inherits from TCFConfig as FVC files can have similar settings to TCF files."""
    ISODATE_FORMAT: typing.ClassVar[str] = '%d/%m/%Y %H:%M:%S'
    wq_model_directories: list = field(default_factory=list, repr=False)

    def _parse_context_class(self):
        return _FVParseContext
    
    def _parser(self):
        """Return the appropriate parser function for this config class."""
        from .parsers.non_recursive_basic_parser import get_fv_commands
        return get_fv_commands
    
    def _apply_context(self, ctx: _ParseContext):
        kwargs = {
            field: (getattr(ctx, field) if field == 'variables' else (getattr(ctx, field).copy() if isinstance(getattr(ctx, field), (list, dict)) else getattr(ctx, field))) for field in _FVC_CONFIG_FIELDS
        }
        self.__dict__.update(kwargs)

    def _process_command(self, control_file: Path, command: 'Command', event_command: 'EventCommand', ctx: _ParseContext) -> bool:
        from .parsers.fvcommand import FVCommand
        if super()._process_command(control_file, command, event_command, ctx):
            return True
        if isinstance(command, FVCommand) and command.is_wq_model_directory() and isinstance(ctx, _FVParseContext):
            ctx.wq_model_directories.append(command)
            return True
        return False
    

_tcf_config_dummy = TCFConfig()  # for accessing TCFConfig.__dataclass_fields__ without an instance
_TCF_CONFIG_FIELDS = set(x for x in TCFConfig.__dataclass_fields__.keys() if not x.startswith('__') and not re.findall(r'[A-Z]', x[0]) and not callable(getattr(_tcf_config_dummy, x)) and x not in ['init_from_tcf'])

_fvc_config_dummy = FVCConfig()  # for accessing FVCConfig.__dataclass_fields__ without an instance
_FVC_CONFIG_FIELDS = set(x for x in FVCConfig.__dataclass_fields__.keys() if not x.startswith('__') and not re.findall(r'[A-Z]', x[0]) and not callable(getattr(_fvc_config_dummy, x)) and x not in ['init_from_tcf'])


def from_config(config: 'TCFConfig | _ParseContext') -> 'TCFConfig':
    """Create a new config snapshot (TCFConfig or FVCConfig) from an existing instance or _ParseContext.

    ``variables`` is passed by reference so that variable definitions
    accumulated during pass 1 remain visible to later commands in the same
    pass (see :class:`TuflowValueExpander`).

    All other mutable collections are shallow-copied so that subsequent
    mutations to the source do not affect the snapshot.
    """
    if isinstance(config, TCFConfig):
        cls = config.__class__
        config_fields = _FVC_CONFIG_FIELDS if cls is FVCConfig else _TCF_CONFIG_FIELDS
    else:
        cls = FVCConfig if isinstance(config, _FVParseContext) else TCFConfig
        config_fields = _FVC_CONFIG_FIELDS if cls is FVCConfig else _TCF_CONFIG_FIELDS

    # return a new instance of the appropriate class, using the CONFIG_FIELDS to determine which fields to copy from the source config
    # "variables" is intentionally passed by reference so that variable definitions accumulate. Otherwise mutable objects are copied.
    kwargs = {
        field: (getattr(config, field) if field == 'variables' else (getattr(config, field).copy() if isinstance(getattr(config, field), (list, dict)) else getattr(config, field))) for field in config_fields
    }
    kwargs['init_from_tcf'] = False  # ensure the new config does not attempt to re-read the TCF
    return cls(**kwargs)


def _copy_parse_context(ctx: _ParseContext) -> _ParseContext:
    cls = _FVParseContext if isinstance(ctx, _FVParseContext) else _ParseContext
    config_fields = _FVC_CONFIG_FIELDS if cls is _FVParseContext else _TCF_CONFIG_FIELDS
    copied = cls(
        **{field: (getattr(ctx, field) if field == 'variables' else (getattr(ctx, field).copy() if isinstance(getattr(ctx, field), (list, dict)) else getattr(ctx, field))) for field in config_fields}
    )
    copied._projection_declared = ctx._projection_declared
    return copied
