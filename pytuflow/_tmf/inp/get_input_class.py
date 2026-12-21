from __future__ import annotations

from . import setting, cf, file, folder, gis, grid, tin, comment, db, inp_build_state, mat, trd, block, time_inp

from ..parsers.command import Command
from ..parsers.fvcommand import FVCommand


def get_input_class(cmd: Command) -> type[inp_build_state.InputBuildState]:
    if cmd.is_read_gis():
        return gis.GisInput
    elif cmd.is_read_grid():
        return grid.GridInput
    elif cmd.is_read_tin():
        return tin.TinInput
    elif cmd.is_mat_dbase():
        return mat.MatDatabaseInput
    elif cmd.is_read_database():
        return db.DatabaseInput
    elif cmd.is_read_file():
        return trd.TuflowReadFileInput
    elif cmd.is_control_file() and not (cmd.is_quadtree_control_file() and cmd.is_quadtree_single_level()):
        return cf.ControlFileInput
    elif cmd.is_time_command():
        return time_inp.TimeInput
    elif isinstance(cmd, FVCommand) and cmd.is_fv_bc_block():
        return block.BCBlockControlInput
    elif isinstance(cmd, FVCommand) and cmd.is_fv_grid_definition_file_block():
        return block.GridDefinitionFileBlockInput
    elif isinstance(cmd, FVCommand) and cmd.is_fv_block():
        return block.BlockControlInput
    elif cmd.is_set_variable():
        # A Set Variable assignment is never a physical input, even if its
        # value contains path separators or a filename-like suffix.
        return setting.SettingInput
    elif cmd.is_value_a_file():
        return file.FileInput
    elif cmd.is_folder(cmd.value, cmd.part_count, cmd.part_index):
        return folder.FolderInput
    elif cmd.command in ['', None]:
        return comment.CommentInput
    elif cmd.is_valid():
        return setting.SettingInput
    raise ValueError('Unknown command type: {}'.format(cmd.command)) from None
