from __future__ import annotations

import logging
import os
import unittest
from contextlib import contextmanager
from logging import StreamHandler
from unittest import TestCase

import pytest

from pytuflow.results import ResultTypeError
from pytuflow._outputs.bc_tables_check import BCTablesCheck
from pytuflow._fm import GXY, FMDAT
from pytuflow._outputs.hyd_tables_check import HydTablesCheck
from pytuflow._outputs.info import INFO
from pytuflow._outputs.tpc import TPC
from pytuflow._outputs.gpkg_1d import GPKG1D
from pytuflow._outputs.gpkg_2d import GPKG2D
from pytuflow._outputs.gpkg_rl import GPKGRL
from pytuflow._outputs.fm_ts import FMTS
from pytuflow._outputs.fv_bc_tide import FVBCTide
from pytuflow._outputs.cross_sections import CrossSections
from pytuflow._outputs.fm_dat import DATCrossSections
from pytuflow._outputs.lp2d import LP2D
from pytuflow import pytuflow_logging


class CustomLoggingHandler(StreamHandler):
    """Custom log handler so that logging can be checked. Use global instance below."""

    def __init__(self):
        super().__init__()
        self.msg_filters = []
        self.msg_count = 0

    @contextmanager
    def with_filter(self, msgs):
        """Use a context manager so that the previous handlers can be restored no matter how the test exits."""
        if msgs is not None:
            self.msg_filters = msgs.copy()
        else:
            self.msg_filters = None
        logger = logging.getLogger('pytuflow')
        exist_hdlrs = logger.handlers.copy()
        for hdlr in exist_hdlrs:
            logger.removeHandler(hdlr)
        logger.addHandler(self)
        yield self
        logger.removeHandler(self)
        for hdlr in exist_hdlrs:
            logger.addHandler(hdlr)
        if self.msg_filters is not None:
            self.msg_filters = []
        self.msg_count = 0

    def handle(self, record):
        if self.msg_filters is None or record.msg in self.msg_filters:
            self.msg_count += 1
        else:
            super().handle(record)


custom_log_handler = CustomLoggingHandler()


class Test_Info_2013(unittest.TestCase):

    def test_load(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual('M04_5m_001', res.name)
        self.assertFalse(res.has_reference_time)

    def test_not_info(self):
        p = './tests/2013/EG00_001_Scen_1+Scen_2.2dm.info'
        try:
            res = INFO(p)
            raise AssertionError('Should have raised an exception')
        except ValueError:
            pass

    def test_blank_info(self):
        p = './tests/2013/M04_5m_001_1d_blank.info'
        try:
            res = INFO(p)
            raise AssertionError('Should have raised an exception')
        except EOFError:
            pass

    def test_channels(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual(54, res.channel_count)
        self.assertEqual(54, len(res.ids('channel')))
        self.assertEqual(54, len(res.ids('q')))
        self.assertEqual(2, len(res.data_types('channel')))
        self.assertEqual(2, len(res.data_types('ds1')))

    def test_nodes(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual(55, res.node_count)
        self.assertEqual(55, len(res.ids('node')))
        self.assertEqual(55, len(res.ids('h')))
        self.assertEqual(1, len(res.data_types('node')))
        self.assertEqual(1, len(res.data_types('ds1.1')))

    def test_id_data_type_context(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual(109, len(res.ids('1d')))
        self.assertEqual(3, len(res.data_types('1d')))

    def test_times(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual(181, len(res.times()))
        self.assertEqual(181, len(res.times(fmt='absolute')))

    def test_time_series(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        ts = res.time_series('ds1', 'q')
        self.assertEqual((181, 1), ts.shape)
        ts = res.time_series(['FC01.24.1', 'FC01.25.1'], 'h')
        self.assertEqual((181, 2), ts.shape)
        ts = res.time_series(None, None)
        self.assertEqual((181, 163), ts.shape)
        ts = res.time_series('ds1', None)
        self.assertEqual((181, 2), ts.shape)
        ts = res.time_series(None, 'flow')
        self.assertEqual((181, 54), ts.shape)
        ts = res.time_series('ds1', 'v', time_fmt='absolute')
        self.assertEqual((181, 1), ts.shape)

    def test_maximums(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        df = res.maximum(['ds1', 'ds2'], ['flow', 'velocity'])
        self.assertEqual((2, 4), df.shape)
        df = res.maximum(['FC01.24.1', 'FC01.25.1'], ['h'])
        self.assertEqual((2, 2), df.shape)
        df = res.maximum(['ds1', 'FC01.24.1'], ['flow', 'level'])
        self.assertEqual((2, 4), df.shape)
        df = res.maximum('ds1', None)
        self.assertEqual((1, 4), df.shape)
        df = res.maximum(None, 'flow')
        self.assertEqual((54, 2), df.shape)
        df = res.maximum(None, None)
        self.assertEqual((109, 6), df.shape)
        df = res.maximum('ds1', 'flow', time_fmt='absolute')
        self.assertEqual((1, 2), df.shape)

    def test_data_types_section(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        self.assertEqual(5, len(res.data_types('section')))

    def test_long_plot(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        df = res.section('ds1', ['bed level', 'h', 'max h', 'pits'], 1)
        self.assertEqual((12, 8), df.shape)

    def test_long_plot_2(self):
        p = './tests/2013/M04_5m_001_1d.info'
        res = INFO(p)
        df = res.section(['FC01.1_R', 'FC01.36'], ['bed level', 'water level', 'pipes'], 1)
        self.assertEqual((4, 7), df.shape)

    def test_long_plot_incorrect_id(self):
        expected_msgs = ['Location "FCo1.1_R" not found in the output - removing.']
        with custom_log_handler.with_filter(expected_msgs) as custom_logger:
            p = './tests/2013/M04_5m_001_1d.info'
            res = INFO(p)
            df = res.section(['FCo1.1_R', 'FC01.36'], ['bed level', 'water level', 'pipes'], 1)
            self.assertEqual((168, 7), df.shape)
            self.assertEqual(1, custom_logger.msg_count)


class Test_TPC_2016(TestCase):

    def test_load(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual('EG14_001', res.name)
        self.assertFalse(res.has_reference_time)

    def test_not_tpc(self):
        p = './tests/2013/M04_5m_001_1d.info'
        try:
            tpc = TPC(p)
            raise AssertionError('Should have raised an exception')
        except ValueError:
            pass

    def test_blank_tpc(self):
        p = './tests/2016/M04_5m_001_not_complete.tpc'
        try:
            tpc = TPC(p)
            raise AssertionError('Should have raised an exception')
        except EOFError:
            pass

    def test_empty_results(self):
        p = './tests/2016/EG00_001.tpc'
        try:
            tpc = TPC(p)
            raise AssertionError('Should have raised an exception')
        except EOFError:
            pass

    def test_channel_count(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(54, res.channel_count)

    def test_node_count(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(53, res.node_count)

    def test_po_count(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(1, res.po_point_count)
        self.assertEqual(1, res.po_line_count)
        self.assertEqual(1, res.po_poly_count)

    def test_rl_count(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(1, res.rl_point_count)
        self.assertEqual(1, res.rl_line_count)
        self.assertEqual(1, res.rl_poly_count)

    def test_times(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        times = res.times()
        self.assertEqual(181, len(times))
        times = res.times(fmt='absolute')
        self.assertEqual(181, len(times))

    def test_times_domain_context(self):
        p = './tests/2016/EG14_001_unique_1d_times.tpc'
        res = TPC(p)
        times = res.times('1d')
        self.assertEqual(91, len(times))
        times = res.times('2d')
        self.assertEqual(181, len(times))
        times = res.times('po_point')
        self.assertEqual(181, len(times))
        times = res.times()
        self.assertEqual(181, len(times))

    def test_times_location_context(self):
        p = './tests/2016/EG14_001_dup_2d_dtype.tpc'
        res = TPC(p)
        times = res.times('po_line')
        self.assertEqual(181, len(times))
        times = res.times('po_line_2')
        self.assertEqual(91, len(times))
        times = res.times()
        self.assertEqual(181, len(times))

    def test_data_types(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(22, len(res.data_types()))

    def test_data_types_2(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(3, len(res.data_types('/node')))

    def test_data_types_static(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        dtypes = res.data_types('static')
        self.assertEqual(4, len(dtypes))

    def test_data_types_temporal(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        dtypes = res.data_types('temporal')
        self.assertEqual(22, len(dtypes))

    def test_data_types_domain_context(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(9, len(res.data_types('1d')))
        self.assertEqual(3, len(res.data_types('node')))
        self.assertEqual(6, len(res.data_types('channel')))
        self.assertEqual(16, len(res.data_types('po')))
        self.assertEqual(4, len(res.data_types('po/line')))
        self.assertEqual(8, len(res.data_types('po/point')))
        self.assertEqual(5, len(res.data_types('po/polygon')))
        self.assertEqual(3, len(res.data_types('rl')))
        self.assertEqual(1, len(res.data_types('rl/point')))
        self.assertEqual(1, len(res.data_types('rl/line')))
        self.assertEqual(1, len(res.data_types('rl/polygon')))

    def test_data_types_location_context(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(4, len(res.data_types('po_line')))

    def test_ids(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(113, len(res.ids()))

    def test_ids_domain_context(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(54, len(res.ids('channel')))
        self.assertEqual(53, len(res.ids('node')))
        self.assertEqual(107, len(res.ids('1d')))
        self.assertEqual(6, len(res.ids('po/rl')))
        self.assertEqual(3, len(res.ids('rl')))
        self.assertEqual(3, len(res.ids('po')))
        self.assertEqual(2, len(res.ids('rl/point/line')))

    def test_ids_data_type_context(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(55, len(res.ids('h')))
        self.assertEqual(56, len(res.ids('q')))
        self.assertEqual(2, len(res.ids('vol')))

    def test_maximums(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual((1, 4), res.maximum('ds1', ['q', 'v']).shape)
        self.assertEqual((1, 2), res.maximum('ds1.1', ['h']).shape)
        self.assertEqual((1, 2), res.maximum('po_line', 'q').shape)
        self.assertEqual((2, 4), res.maximum('rl/po', 'h').shape)

    def test_time_series(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        ts = res.time_series('po_line', 'flow')
        self.assertEqual((181, 1), ts.shape)
        ts = res.time_series('ds1', 'flow')
        self.assertEqual((181, 1), ts.shape)
        ts = res.time_series(['ds1', 'ds2'], 'flow')
        self.assertEqual((181, 2), ts.shape)
        ts = res.time_series('ds1', ['flow', 'velocity'])
        self.assertEqual((181, 2), ts.shape)
        ts = res.time_series('rl/po', 'q')
        self.assertEqual((181, 2), ts.shape)
        ts = res.time_series('po', None)
        self.assertEqual((181, 17), ts.shape)
        ts = res.time_series(['po_line', 'ds1'], 'q')
        self.assertEqual((181, 2), ts.shape)

    def test_time_series_different_time_index_1d(self):
        p = './tests/2016/EG14_001_unique_1d_times.tpc'
        res = TPC(p)
        ts = res.time_series(['po_line', 'ds1'], 'q')
        self.assertEqual((181, 4), ts.shape)
        ts = res.time_series(['po_line', 'rl_line'], 'flow')
        self.assertEqual((181, 2), ts.shape)

    def test_time_series_different_time_index_po(self):
        p = './tests/2016/EG14_001_dup_2d_dtype.tpc'
        res = TPC(p)
        ts = res.time_series(['po_line', 'po_line_2'], 'q')
        self.assertEqual((181, 4), ts.shape)
        ts = res.time_series(['po_line', 'po_line_2'], 'q', time_fmt='absolute')
        self.assertEqual((181, 4), ts.shape)

    def test_time_series_empty(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        df = res.time_series('channel', 'water level')
        assert df.empty
        df = res.time_series('FC01.2_R', 'water level')
        assert df.empty

    def test_long_plot_result_types(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual(7, len(res.data_types('section')))

    def test_long_plot(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        df = res.section('ds1', ['bed level', 'water level'], 1)
        self.assertEqual((12, 6), df.shape)

    def test_long_plot_2(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        df = res.section('ds1', ['bed level', 'pipes', 'pits', 'water level'], 1)
        self.assertEqual((12, 8), df.shape)

    def test_long_plot_3(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        df = res.section('ds1', ['bed level', 'water level', 'max water level'], 1)
        self.assertEqual((12, 7), df.shape)

    def test_long_plot_error(self):
        msgs = ['Location "ds0" not found in the output - removing.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2016/EG14_001.tpc'
            res = TPC(p)
            try:
                df = res.section('ds0', ['bed level', 'water level'], 1)
                raise AssertionError('Should have raised an exception')
            except ValueError:
                self.assertEqual(1, custom_logger.msg_count)

    def test_long_plot_error_2(self):
        msgs = ['Data type "lvl" is not a valid section data type or not in output - removing.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2016/EG14_001.tpc'
            res = TPC(p)
            try:
                df = res.section('ds1', 'lvl', 1)
                raise AssertionError('Should have raised an exception')
            except ValueError:
                self.assertEqual(1, custom_logger.msg_count)

    def test_long_plot_limit_branch(self):
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        df = res.section('FC01.36', 'bed level', -1)
        self.assertEqual(4, df['branch_id'].nunique())
        df = res.section('FC01.36', 'bed level', -1, branch_limit=1)
        self.assertEqual(1, df['branch_id'].nunique())
        df = res.section('FC01.36', 'bed level', -1, branch_limit=2)
        self.assertEqual(2, df['branch_id'].nunique())

        df1 = res.section('FC01.36', 'bed level', -1, branch_limit=1)
        res._lp = None
        df2 = res.section('FC01.36', 'bed level', -1, branch_limit=1)
        self.assertTrue((df2 == df1).all().all())

    def test_connectivity_short_circuits_based_on_branch_limit(self):
        from pytuflow._outputs.helpers.lp_1d import Connectivity
        p = './tests/2016/EG14_001.tpc'
        res = TPC(p)
        res._load()
        
        conn = Connectivity(res._channel_info, res._node_info, 'FC01.32', 'FC01.36', branch_limit=999)
        self.assertTrue(conn)
        self.assertEqual(5, len(conn._processed_branches))

        conn = Connectivity(res._channel_info, res._node_info, 'FC01.32', 'FC01.36', branch_limit=1)
        self.assertTrue(conn)
        self.assertEqual(2, len(conn._processed_branches))

    def test_tpc_encoding(self):
        p = './tests/tpc_encoding_error/EG14_001.tpc'
        res = TPC(p)
        self.assertEqual('EG14_001', res.name)

    def test_tpc_2d_only(self):
        p = './tests/tpc_2d_only/EG03_007.tpc'
        self.assertFalse(TPC._looks_empty(p))


class Test_TPC_NC(TestCase):

    def test_load(self):
        p = './tests/nc_ts/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual('EG15_001', res.name)
        self.assertFalse(res.has_reference_time)

    def test_times(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            self.assertEqual(181, len(res.times()))
            self.assertEqual(181, len(res.times(fmt='absolute')))
            self.assertEqual(181, len(res.times('channel')))
            self.assertEqual(181, len(res.times('node')))
            self.assertEqual(181, len(res.times('po')))
            self.assertEqual(181, len(res.times('rl')))

    def test_data_types(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            self.assertEqual(24, len(res.data_types()))
            self.assertEqual(8, len(res.data_types('channel')))
            self.assertEqual(5, len(res.data_types('node')))
            self.assertEqual(16, len(res.data_types('po')))
            self.assertEqual(3, len(res.data_types('rl')))
            self.assertEqual(4, len(res.data_types('po/line')))
            self.assertEqual(10, len(res.data_types('pit10')))
            self.assertEqual(13, len(res.data_types('1d')))

    def test_ids(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            self.assertEqual(58, len(res.ids()))
            self.assertEqual(30, len(res.ids('channel')))
            self.assertEqual(34, len(res.ids('node')))

    def test_maximums(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            df = res.maximum('pit10', 'q')
            self.assertEqual((1, 2), df.shape)
            df = res.maximum('pit10', ['q', 'h'])
            self.assertEqual((1, 4), df.shape)

    def test_time_series(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            df = res.time_series('po_line', 'flow')
            self.assertEqual((181, 1), df.shape)
            df = res.time_series('po', ['q', 'h', 'vol'])
            self.assertEqual((181, 3), df.shape)

    def test_section(self):
        msgs = ['TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/nc_ts/EG15_001.tpc'
            res = TPC(p)
            df = res.section('pipe1', ['bed level', 'max water level'], 0.5)
            self.assertEqual((10, 6), df.shape)


class Test_TPC_2019(TestCase):

    def test_load(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual('EG15_001', res.name)
        self.assertFalse(res.has_reference_time)

    def test_load_reference_time(self):
        p = './tests/2020/EG07_1D2D_5m_001_CLA.tpc'
        res = TPC(p)
        self.assertTrue(res.has_reference_time)

    def test_load_po_same_name_diff_geom(self):
        p = './tests/tpc_same_name_diff_geom/EG02_010.tpc'
        res = TPC(p)
        res._load()
        self.assertEqual('EG02_010', res.name)
        self.assertEqual(['flow'], res.data_types('line'))

    def test_data_types_3d(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        dt3d = res.data_types('timeseries/3d')
        self.assertEqual(0, len(dt3d))
        dt3d = res.data_types('section/3d')
        self.assertEqual(0, len(dt3d))

    def test_data_types_timeseries(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        dt = res.data_types('timeseries')
        self.assertEqual(9, len(dt))

    def test_channel_count(self):
        p = './tests/2019/M03_5m_001.tpc'
        res = TPC(p)
        self.assertEqual(3, res.channel_count)

    def test_node_count(self):
        p = './tests/2019/M03_5m_001.tpc'
        res = TPC(p)
        self.assertEqual(6, res.node_count)

    def test_rl_count(self):
        p = './tests/2019/M03_5m_001.tpc'
        res = TPC(p)
        self.assertEqual(1, res.rl_point_count)
        self.assertEqual(1, res.rl_line_count)
        self.assertEqual(1, res.rl_poly_count)

    def test_channel_ids(self):
        msgs = [
            'TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Node Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Losses for domain 1D.',

        ]
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2019/M03_5m_001.tpc'
            res = TPC(p)
            self.assertEqual(3, len(res.ids('channel')))

    def test_channel_ids_2(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        ids = res.ids('entry loss')
        self.assertEqual(18, len(ids))

    def test_node_ids(self):
        msgs = [
            'TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Node Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Losses for domain 1D.',

        ]
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2019/M03_5m_001.tpc'
            res = TPC(p)
            self.assertEqual(6, len(res.ids('node')))

    def test_rl_ids(self):
        msgs = [
            'TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Node Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Losses for domain 1D.',

        ]
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2019/M03_5m_001.tpc'
            res = TPC(p)
            self.assertEqual(3, len(res.ids('rl')))

    def test_time_series(self):
        msgs = [
            'TPC._load_time_series_nc(): No data found in NetCDF file for Flow Areas for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Node Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Regime for domain 1D.',
            'TPC._load_time_series_nc(): No data found in NetCDF file for Channel Losses for domain 1D.',

        ]
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2019/M03_5m_001.tpc'
            res = TPC(p)
            ts = res.time_series('FC01.1_R', 'flow')
            self.assertEqual((91, 1), ts.shape)
            ts = res.time_series('RL region 1', 'vol')
            self.assertEqual((91, 1), ts.shape)

    def test_long_plot(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        df = res.section('pipe1', ['bed elevation', 'water level', 'pipes', 'pits'], 1)
        self.assertEqual((10, 8), df.shape)

    def test_all_results(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        df = res.time_series(None, None)
        self.assertEqual((37, 246), df.shape)

    def test_maximums(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        df = res.maximum(None, None)
        self.assertEqual((52, 6), df.shape)

    def test_section_max_water_level(self):
        p = './tests/2020/EG15_001.tpc'
        res = TPC(p)
        df = res.section('pipe1', 'max water level', 1)
        self.assertEqual(42.5066, df['max water level'].max())

    def test_branched_section(self):
        p = './tests/branched_section/EG15_001.tpc'
        res = TPC(p)
        df = res.section('Pipe14', 'bed level', 99)
        self.assertEqual(8, df[df['branch_id'] == 0].shape[0])
        self.assertEqual(6, df[df['branch_id'] == 1].shape[0])


class Test_TPC_SWMM(TestCase):

    def test_load(self):
        p = './tests/tpc_swmm/TS02_5m_001.tpc'
        res = TPC(p)
        self.assertEqual('TS02_5m_001', res.name)
        self.assertEqual(21, res.node_count)
        self.assertEqual(17, res.channel_count)

        df = res.time_series('pipe1', 'flow')
        self.assertEqual((181, 1), df.shape)

        self.assertTrue(res.has_reference_time)

class Test_TPC_GPKG(TestCase):

    def test_load(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual('EG15_001', res.name)
        self.assertTrue(res.has_reference_time)

    def test_times(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual(181, len(res.times()))

    def test_data_types(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual(24, len(res.data_types()))

    def test_data_types_context(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual(10, len(res.data_types('line')))

    def test_ids(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        self.assertEqual(58, len(res.ids()))

    def test_maximums(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        df = res.maximum('Pipe1', 'v')
        self.assertEqual((1, 2), df.shape)
        df = res.maximum('po_point', 'h')
        self.assertEqual((1, 2), df.shape)
        df = res.maximum('po_line', 'qa')
        self.assertEqual((1, 2), df.shape)

    def test_time_series(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        df = res.time_series('pit2', ['h', 'q'])
        self.assertEqual((181, 2), df.shape)

    def test_section(self):
        p = './tests/tpc_gpkg/EG15_001.tpc'
        res = TPC(p)
        df = res.section('pipe1', ['Bed Level', 'water level'], 1)
        self.assertEqual((10, 6), df.shape)

    def test_tpc_gpkg_swmm_initial_load(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        self.assertEqual('basin_HPC-2m_SWMM_____2016_8_12', res.name)
        self.assertEqual(8, res.po_point_count)
        self.assertEqual(6, res.node_count)
        self.assertEqual(False, res._loaded)  # an initial load only

    def test_tpc_gpkg_swmm_times(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        times = res.times()
        self.assertEqual(286, len(times))

    def test_tpc_gpkg_swmm_ids(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        ids = res.ids()
        self.assertEqual(18, len(ids))
        ids = res.ids('1d/node')
        self.assertEqual(6, len(ids))

    def test_tpc_gpkg_swmm_data_types(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        dtypes = res.data_types()
        self.assertEqual(20, len(dtypes))
        dtypes = res.data_types('1d')
        self.assertEqual(12, len(dtypes))

    def test_tpc_gpkg_swmm_maximums(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        df = res.maximum('Underdrain', 'q')
        self.assertEqual((1, 2), df.shape)

    def test_tpc_gpkg_swmm_time_series(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        df = res.time_series('Underdrain', 'q')
        self.assertEqual((286, 1), df.shape)

    def test_tpc_gpkg_swmm_ids_polygon(self):
        p = './tests/swmm_subcatchment/TS03_5m_001.tpc'
        res = TPC(p)
        ids = res.ids('polygon')
        self.assertEqual(14, len(ids))
        ids = res.ids('subcatchment')
        self.assertEqual(14, len(ids))

    def test_tpc_gpkg_swmm_maximums_polygon(self):
        p = './tests/swmm_subcatchment/TS03_5m_001.tpc'
        res = TPC(p)
        df = res.maximum('SPit2', 'Rainfall')
        self.assertEqual((1, 2), df.shape)

    def test_tpc_gpkg_swmm_time_series_polygon(self):
        p = './tests/swmm_subcatchment/TS03_5m_001.tpc'
        res = TPC(p)
        df = res.time_series('SPit2', 'Rainfall')
        self.assertEqual((181, 1), df.shape)
        self.assertEqual(['polygon/rainfall/SPit2'], df.columns.tolist())

    def test_tpc_gpkg_swmm_maximums_polygon_filter(self):
        p = './tests/swmm_subcatchment/TS03_5m_001.tpc'
        res = TPC(p)
        df = res.maximum('polygon', 'Rainfall')
        self.assertEqual((14, 2), df.shape)
        self.assertEqual(['polygon/rainfall/max', 'polygon/rainfall/tmax'], df.columns.tolist())
        self.assertIn('SPit2', df.index)

    def test_tpc_gpkg_swmm_time_series_polygon_filter(self):
        p = './tests/swmm_subcatchment/TS03_5m_001.tpc'
        res = TPC(p)
        df = res.time_series('polygon', 'Rainfall')
        self.assertEqual((181, 14), df.shape)
        self.assertTrue(all(c.startswith('polygon/rainfall/') for c in df.columns))
    def test_tpc_gpkg_swmm_section(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        df = res.section('Underdrain', ['Bed Level', 'water level'], 1)
        self.assertEqual((6, 6), df.shape)

    def test_tpc_gpkg_swmm_section_2(self):
        p = './tests/tpc_gpkg/basin_HPC-2m_SWMM_____2016_8_12.tpc'
        res = TPC(p)
        df = res.section('Underdrain', ['Bed Level', 'water level', 'pits'], 1)
        self.assertEqual((6, 7), df.shape)


class Test_TPC_Frankenmodel(TestCase):

    def test_load(self):
        p = './tests/2021/frankenmodel.tpc'
        res = TPC(p)
        self.assertEqual('frankenmodel', res.name)
        self.assertTrue(res.has_reference_time)

    def test_times(self):
        msgs = ['TPC._load_po_info(): Missing or invalid PLOT.csv. Using TPC to guess PO geometry.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2021/frankenmodel.tpc'
            res = TPC(p)
            times = res.times()
            self.assertEqual(73, len(times))
            times = res.times('2d')
            self.assertEqual(73, len(times))
            times = res.times('1d')
            self.assertEqual(0, len(times))
            times = res.times('ADCP1')
            self.assertEqual(73, len(times))

    def test_ids(self):
        msgs = ['TPC._load_po_info(): Missing or invalid PLOT.csv. Using TPC to guess PO geometry.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2021/frankenmodel.tpc'
            res = TPC(p)
            ids = res.ids()
            self.assertEqual(9, len(ids))
            ids = res.ids('2d')
            self.assertEqual(9, len(ids))
            ids = res.ids('h')
            self.assertEqual(3, len(ids))
            ids = res.ids('sal')
            self.assertEqual(3, len(ids))
            ids = res.ids('salt flux')
            self.assertEqual(6, len(ids))
            ids = res.ids('sed 1 flux')
            self.assertEqual(6, len(ids))

    def test_data_types(self):
        msgs = ['TPC._load_po_info(): Missing or invalid PLOT.csv. Using TPC to guess PO geometry.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2021/frankenmodel.tpc'
            res = TPC(p)
            dtypes = res.data_types()
            self.assertEqual(18, len(dtypes))
            dtypes = res.data_types('ADCP1')
            self.assertEqual(9, len(dtypes))
            dtypes = res.data_types('ns1')
            self.assertEqual(9, len(dtypes))

    def test_maximums(self):
        msgs = ['TPC._load_po_info(): Missing or invalid PLOT.csv. Using TPC to guess PO geometry.',
                'Data type "tracer conc" is not a valid section data type or not in output - removing.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2021/frankenmodel.tpc'
            res = TPC(p)
            df = res.maximum('ADCP1', 'tracer 1 conc')
            self.assertEqual((1, 2), df.shape)
            with pytest.raises(ValueError):
                df = res.maximum('ADCP1', 'tracer conc')

    def test_time_series(self):
        msgs = ['TPC._load_po_info(): Missing or invalid PLOT.csv. Using TPC to guess PO geometry.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/2021/frankenmodel.tpc'
            res = TPC(p)
            ts = res.time_series(None, None)
            self.assertEqual((73, 81), ts.shape)
            ts = res.time_series('ADCP1', None)
            self.assertEqual((73, 9), ts.shape)
            ts = res.time_series('ns1', 'sed 1 bedload flux')
            self.assertEqual((73, 1), ts.shape)


class Test_StructureGroups(TestCase):

    def test_tpc(self):
        p = './tests/structure_groups/EG10_005.tpc'
        res = TPC(p)
        data_types = res.data_types()
        self.assertTrue('u-s structure water level' in data_types)
        self.assertTrue('d-s structure water level' in data_types)
        df = res.time_series('bridge1', 'u-s structure water level')
        self.assertEqual((181, 1), df.shape)
        df = res.time_series('bridge1', 'd-s structure water level')
        self.assertEqual((181, 1), df.shape)


class Test_GPKG1D(TestCase):

    def test_load(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual('M06_5m_003_SWMM', res.name)
        self.assertTrue(res.has_reference_time)

    def test_load_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual('EG15_001', res.name)

    def test_load_gpkg_with_all_nan(self):
        p = './tests/gpkg_ts/OneStreet_HPC5m_SWMM_Steep_PB50_AUTO_pt19cms_001_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(17, len(res.data_types()))

    def test_not_gpkg(self):
        p = './tests/2023/projection.gpkg'
        try:
            res = GPKG1D(p)
            raise AssertionError('Should have raised an exception')
        except ValueError:
            pass

    def test_channel_count(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(18, res.channel_count)

    def test_channel_count_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(30, res.channel_count)

    def test_node_count(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(22, res.node_count)

    def test_node_count_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(34, res.node_count)

    def test_times(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        ts = res.times()
        self.assertEqual(37, len(ts))

    def test_times_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        ts = res.times()
        self.assertEqual(181, len(ts))

    def test_channel_ids(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(18, len(res.ids('channel')))

    def test_channel_ids_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(30, len(res.ids('channel')))

    def test_node_ids(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(22, len(res.ids('node')))

    def test_node_ids_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(34, len(res.ids('node')))

    def test_channel_result_types(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(5, len(res.data_types('channel')))

    def test_channel_result_types_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(9, len(res.data_types('channel')))

    def test_node_result_types(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        self.assertEqual(7, len(res.data_types('node')))

    def test_node_result_types_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        self.assertEqual(5, len(res.data_types('node')))

    def test_time_series(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        ts = res.time_series('FC01.1_R', ['q', 'v'])
        self.assertEqual((37, 2), ts.shape)

    def test_time_series_2(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        ts = res.time_series('FC01.1_R', ['q', 'v'])
        self.assertEqual((181, 2), ts.shape)

    def test_long_plot(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.section('pipe1', ['Bed Level', 'water level'], 1)
        self.assertEqual((10, 6), df.shape)

    def test_long_plot2(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.section('pipe1', ['bed level', 'pipes', 'pits'], 1)
        self.assertEqual((10, 7), df.shape)

    def test_long_plot3(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.section('pipe1', ['bed level', 'pipes', 'water level', 'max h'], 1)
        self.assertEqual((10, 8), df.shape)

    def test_long_plot4(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.section('pipe1', ['bed level', 'pipes', 'water level'], 1)
        self.assertEqual((10, 7), df.shape)

    def test_long_plot5(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        df = res.section('pipe1', ['bed level', 'pipes', 'pits'], 1)
        self.assertEqual((10, 7), df.shape)

    def test_section_multiple_pipes_with_pits(self):
        p = './tests/2023/EG15_001_TS_1D.gpkg'
        res = GPKG1D(p)
        df = res.section(['pipe10', 'pipe11'], ['pits'], 1)
        self.assertEqual((4, 5), df.shape)

    def test_maximums_2(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.maximum('pipe1', 'q')
        self.assertEqual((1, 2), df.shape)

    def test_maximums_3(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.maximum('pipe1', None)
        self.assertEqual((1, 10), df.shape)

    def test_maximums_4(self):
        p = './tests/2023/M06_5m_003_SWMM_swmm_ts.gpkg'
        res = GPKG1D(p)
        df = res.maximum(['Pipe1', 'Pipe2', 'pipe3'], None)
        self.assertEqual((3, 10), df.shape)


class Test_GPKG2D(TestCase):

    def test_load(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        self.assertEqual('EG15_001', res.name)
        self.assertTrue(res.has_reference_time)

    def test_times(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        self.assertEqual(181, len(res.times()))

    def test_data_types(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        self.assertEqual(16, len(res.data_types()))
        self.assertEqual(16, len(res.data_types('timeseries')))
        # self.assertEqual(4, len(res.data_types('line')))  # source results are wrong

    def test_ids(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        self.assertEqual(3, len(res.ids()))

    def test_maximums(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        df = res.maximum('po_point', 'h')
        self.assertEqual((1, 2), df.shape)

    def test_time_series(self):
        p = './tests/tpc_gpkg/EG15_001_TS_2D.gpkg'
        res = GPKG2D(p)
        df = res.time_series('po_poly', 'vol')
        self.assertEqual((181, 1), df.shape)


class Test_GPKGRL(TestCase):

    def test_load(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        self.assertEqual('EG15_001', res.name)
        self.assertTrue(res.has_reference_time)

    def test_times(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        self.assertEqual(181, len(res.times()))

    def test_data_types(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        self.assertEqual(3, len(res.data_types()))
        self.assertEqual(3, len(res.data_types('timeseries')))
        # self.assertEqual(4, len(res.data_types('line')))  # source results are wrong

    def test_ids(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        self.assertEqual(3, len(res.ids()))

    def test_maximums(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        df = res.maximum('rl_point', 'h')
        self.assertEqual((1, 2), df.shape)

    def test_time_series(self):
        p = './tests/tpc_gpkg/EG15_001_TS_RL.gpkg'
        res = GPKGRL(p)
        df = res.time_series('rl_point', 'h')
        self.assertEqual((181, 1), df.shape)


class Test_FM_TS(unittest.TestCase):

    def test_gxy(self):
        p = './tests/fm/zzn/FMT_M01_001.gxy'
        gxy = GXY(p)
        self.assertEqual((115, 2), gxy.node_df.shape)
        self.assertEqual((122, 2), gxy.link_df.shape)

    def test_load(self):
        from pytuflow._fm import DAT
        p = './tests/fm/zzn/FMT_M01_001.dat'
        dat = DAT(p)
        self.assertEqual(115, len(dat.units))
        self.assertEqual(2, len(dat.unit('JUNCTION_OPEN_FC02.01d').ups_units))

    def test_load_2(self):
        from pytuflow._fm import DAT
        p = './tests/fm/gui_csv/LBE_TBP3_10PC_350.dat'
        dat = DAT(p)
        self.assertEqual(242, len(dat.units))

    def test_load_3(self):
        from pytuflow._fm import DAT
        p = './tests/fm/River_Sections_w_Junctions.dat'
        dat = DAT(p)
        self.assertEqual(1, len(dat.unit('RIVER_SECTION_US_2').dns_units))
        self.assertEqual(2, len(dat.unit('JUNCTION_OPEN_US_3').dns_units))
        self.assertEqual(2, len(dat.unit('JUNCTION_OPEN_DS_3').ups_units))

    def test_load_python_csv(self):
        p = './tests/fm/python_csv/FMT_M01_001.csv'
        res = FMTS(p)
        self.assertEqual('FMT_M01_001', res.name)

    def test_load_gui_csv_without_header_all_results(self):
        p = './tests/fm/gui_csv/LBE_TBP3_0100F_BASE_350_BM_HPC_GPU_one_column_per_node_all.csv'
        res = FMTS(p, None, None)
        self.assertEqual('LBE_TBP3_0100F_BASE_350_BM_HPC_GPU_one_column_per_node_all', res.name)

    def test_load_gui_csv_with_header_all_results(self):
        p = './tests/fm/gui_csv/LBE_TBP3_0100F_BASE_350_BM_HPC_GPU_one_column_per_node_all_header.csv'
        res = FMTS(p, None, None)
        self.assertEqual('LBE_TBP3_0100F_BASE_350_BM_HPC_GPU', res.name)

    def test_load_zzn(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        res = FMTS(p, None, None)
        self.assertEqual('FMT_M01_001', res.name)

    def test_load_with_dat(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        self.assertEqual('FMT_M01_001', res.name)

    def test_load_with_gxy(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        gxy = './tests/fm/zzn/FMT_M01_001.gxy'
        res = FMTS(p, None, gxy)
        self.assertEqual('FMT_M01_001', res.name)

    def test_load_nodes(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        gxy = './tests/fm/zzn/FMT_M01_001.gxy'
        res = FMTS(p, dat, gxy)
        self.assertEqual(115, res.node_count)

    def test_load_channels(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        gxy = './tests/fm/zzn/FMT_M01_001.gxy'
        res = FMTS(p, dat, gxy)
        self.assertEqual(122, res.channel_count)

    def test_times(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        ts = res.times()
        self.assertEqual(37, len(ts))
        ts = res.times(fmt='absolute')
        self.assertEqual(37, len(ts))
        ts = res.times('FC01.34')
        self.assertEqual(37, len(ts))

    def test_ids(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        self.assertEqual(103, len(res.ids()))
        self.assertEqual(115, len(res.ids('node')))
        self.assertEqual(122, len(res.ids('channel')))

    def test_data_types(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        self.assertEqual(6, len(res.data_types()))
        self.assertEqual(6, len(res.data_types('node')))
        self.assertEqual(0, len(res.data_types('channel')))

    def test_data_types_static(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        dtypes = res.data_types('static')
        self.assertEqual(9, len(dtypes))

    def test_lp_types(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        self.assertEqual(14, len(res.data_types('section')))

    def test_maximums(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        df = res.maximum('FC01.25', 'flow')
        self.assertEqual((1, 2), df.shape)

    def test_timeseries(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        ts = res.time_series('FC01.25', 'h')
        self.assertEqual((37, 1), ts.shape)

    def test_lp(self):
        p = './tests/fm/zzn/FMT_M01_001.zzn'
        dat = './tests/fm/zzn/FMT_M01_001.dat'
        res = FMTS(p, dat)
        df = res.section('FC01.11', ['bed level', 'water level'], 1)
        self.assertEqual((200, 6), df.shape)
        df = res.section('FC01.11', ['bed level', 'max water level', 'pipes'], -1)
        self.assertEqual((200, 7), df.shape)

    def test_lp_incorrect_id(self):
        msgs = ['FMTS.section(): Could not find a valid UID for fco1.31 - removing.']
        with custom_log_handler.with_filter(msgs) as custom_logger:
            p = './tests/fm/zzn/FMT_M01_001.zzn'
            dat = './tests/fm/zzn/FMT_M01_001.dat'
            res = FMTS(p, dat)
            df = res.section(['fco1.31', 'fc01.25'], 'max stage', -1)
            self.assertEqual((450, 5), df.shape)
            self.assertEqual(1, custom_logger.msg_count)


class Test_HydTables(unittest.TestCase):

    def test_load(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(res.name, 'EG14_001')
        self.assertFalse(res.has_reference_time)

    def test_load_2(self):  # all cross-sections are in one CSV file
        p = './tests/hyd_tables/EG14_CONCAT_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(res.name, 'EG14_CONCAT_001')

    def test_load_3(self):  # HW table mingled in
        p = './tests/hyd_tables/EG14_CONCAT_HW_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(res.name, 'EG14_CONCAT_HW_001')

    def test_not_hyd_tables(self):
        p = './tests/bc_tables/EG14_001_1d_bc_tables_check.csv'
        try:
            res = HydTablesCheck(p)
            raise AssertionError('Should have raised an exception')
        except ResultTypeError:
            pass

    def test_empty_hyd_tables(self):
        p = './tests/hyd_tables/EG14_001_empty_1d_ta_tables_check.csv'
        try:
            res = HydTablesCheck(p)
            raise AssertionError('Should have raised an exception')
        except EOFError:
            pass

    def test_cross_section_count(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(55, res.cross_section_count)

    def test_cross_section_count_2(self):
        p = './tests/hyd_tables/EG14_CONCAT_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(55, res.cross_section_count)

    def test_cross_section_count_3(self):
        p = './tests/hyd_tables/EG14_CONCAT_HW_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(55, res.cross_section_count)

    def test_channel_count(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        self.assertEqual(52, res.channel_count)

    def test_ids(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids()
        self.assertEqual(107, len(ids))

    def test_ids_2(self):
        p = './tests/hyd_tables/EG14_CONCAT_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids()
        self.assertEqual(107, len(ids))

    def test_ids_3(self):
        p = './tests/hyd_tables/EG14_CONCAT_HW_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids()
        self.assertEqual(107, len(ids))

    def test_ids_ctx(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids('channel')
        self.assertEqual(52, len(ids))
        ids = res.ids('xs')
        self.assertEqual(55, len(ids))
        ids = res.ids('proc')
        self.assertEqual(55, len(ids))
        ids = res.ids('elevation')
        self.assertEqual(55, len(ids))
        ids = res.ids('xz')
        self.assertEqual(55, len(ids))
        ids = res.ids('hw')
        self.assertEqual(0, len(ids))

    def test_ids_ctx_2(self):
        p = './tests/hyd_tables/EG14_CONCAT_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids('channel')
        self.assertEqual(52, len(ids))
        ids = res.ids('xs')
        self.assertEqual(55, len(ids))
        ids = res.ids('proc')
        self.assertEqual(55, len(ids))
        ids = res.ids('elevation')
        self.assertEqual(55, len(ids))
        ids = res.ids('xz')
        self.assertEqual(55, len(ids))
        ids = res.ids('hw')
        self.assertEqual(0, len(ids))

    def test_ids_ctx_3(self):
        p = './tests/hyd_tables/EG14_CONCAT_HW_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        ids = res.ids('channel')
        self.assertEqual(52, len(ids))
        ids = res.ids('xs')
        self.assertEqual(54, len(ids))
        ids = res.ids('proc')
        self.assertEqual(55, len(ids))
        ids = res.ids('elevation')
        self.assertEqual(54, len(ids))
        ids = res.ids('xz')
        self.assertEqual(54, len(ids))
        ids = res.ids('hw')
        self.assertEqual(1, len(ids))

    def test_data_types(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        dtypes = res.data_types()
        self.assertEqual(14, len(dtypes))

    def test_data_types_2(self):
        p = './tests/hyd_tables/EG14_CONCAT_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        dtypes = res.data_types()
        self.assertEqual(14, len(dtypes))

    def test_data_types_3(self):
        p = './tests/hyd_tables/EG14_CONCAT_HW_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        dtypes = res.data_types()
        self.assertEqual(14, len(dtypes))

    def test_data_types_4(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        dtypes = res.data_types('section')
        self.assertEqual(14, len(dtypes))
        dtypes = res.data_types('section/channel')
        self.assertEqual(8, len(dtypes))

    def test_data_types_ctx(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        dtypes = res.data_types('xs')
        self.assertEqual(2, len(dtypes))
        dtypes = res.data_types('processed')
        self.assertEqual(8, len(dtypes))
        dtypes = res.data_types('XZ')
        self.assertEqual(10, len(dtypes))
        dtypes = res.data_types('FC01.25')
        self.assertEqual(8, len(dtypes))

    def test_section(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        df = res.section(['FC01.25', 'FC01.39'], 'flow width')
        self.assertEqual((39, 4), df.shape)

    def test_section_2(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        df = res.section('1d_xs_M14_C121', 'elev')
        self.assertEqual((30, 2), df.shape)

    def test_section_3(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        res = HydTablesCheck(p)
        df = res.section('FC01.25', 'wetted perimeter')
        self.assertEqual((39, 2), df.shape)


class Test_BC_Tables(unittest.TestCase):

    def test_load_2d_bc_tables(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        self.assertEqual('EG00_001', res.name)
        self.assertFalse(res.has_reference_time)

    def test_load_1d_bc_tables(self):
        p = './tests/bc_tables/EG14_001_1d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        self.assertEqual('EG14_001', res.name)

    def test_not_bc_tables(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        try:
            res = BCTablesCheck(p)
            raise AssertionError('Should have raised an exception')
        except ResultTypeError:
            pass

    def test_emtpy_bc_tables(self):
        p = './tests/bc_tables/EG00_001_empty_2d_bc_tables_check.csv'
        try:
            res = BCTablesCheck(p)
            raise AssertionError('Should have raised an exception')
        except EOFError:
            pass

    def test_times(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        times = res.times()
        self.assertEqual(41, len(times))

    def test_times_ctx(self):
        p = './tests/bc_tables/EG14_001_1d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        times = res.times('QT')
        self.assertEqual(41, len(times))
        times = res.times('FC01')
        self.assertEqual(41, len(times))

    def test_ids(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        ids = res.ids()
        self.assertEqual(2, len(ids))

    def test_ids_2(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        ids = res.ids('QT')
        self.assertEqual(1, len(ids))

    def test_ids_3(self):
        p = './tests/bc_tables/EG14_001_1d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        ids = res.ids()
        self.assertEqual(2, len(ids))

    def test_ids_4(self):
        p = './tests/bc_tables/EG14_001_1d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        ids = res.ids('BC000001')
        self.assertEqual(1, len(ids))

    def test_data_types(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        rts = res.data_types()
        self.assertEqual(2, len(rts))

    def test_data_types_2(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        rts = res.data_types('FC01')
        self.assertEqual(1, len(rts))

    def test_data_types_3(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        dtypes = res.data_types('timeseries')
        self.assertEqual(2, len(dtypes))
        dtypes = res.data_types('section')
        self.assertEqual(0, len(dtypes))
        dtypes = res.data_types('timeseries/3d')
        self.assertEqual(0, len(dtypes))

    def test_time_series(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        df = res.time_series('FC01', 'QT')
        self.assertEqual((41, 2), df.shape)

    def test_time_series_2(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        df = res.time_series(None, None)
        self.assertEqual((102, 4), df.shape)

    def test_maximums(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        df = res.maximum('FC01', None)
        self.assertEqual((1, 2), df.shape)

    def test_maximums_2(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        df = res.maximum(None, None)
        self.assertEqual((1, 2), df.shape)

    def test_section(self):
        p = './tests/bc_tables/EG00_001_2d_bc_tables_check.csv'
        res = BCTablesCheck(p)
        try:
            df = res.section('FC01', ['HQ'], 1)
            raise Exception('Should have raised a NotImplementedError')
        except NotImplementedError as e:
            pass


class Test_FVBCTide(unittest.TestCase):

    def test_load(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        self.assertEqual('Cudgen_Tide', res.name)
        self.assertEqual('Cudgen_Tide[TZ:UTC]', res.name_tz)
        self.assertTrue(res.has_reference_time)

    def test_not_fv_bc_tide(self):
        p = './tests/hyd_tables/EG14_001_1d_ta_tables_check.csv'
        try:
            res = FVBCTide(p, p)
            raise AssertionError('Should have raised an exception')
        except ValueError:
            pass

    def test_ids(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        ids = res.ids()
        self.assertEqual(13, len(ids))

    def test_node_ids(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        ids = res.ids('node')
        self.assertEqual(12, len(ids))

    def test_node_count(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        self.assertEqual(12, res.node_count)

    def test_node_string_ids(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        ids = res.ids('line')
        self.assertEqual(1, len(ids))

    def test_node_string_count(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        self.assertEqual(1, res.node_string_count)

    def test_result_types(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        rts = res.data_types()
        self.assertEqual(1, len(rts))

    def test_node_result_types(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        rts = res.data_types('node')
        self.assertEqual(1, len(rts))
        rts = res.data_types('Ocean_pt_1')
        self.assertEqual(1, len(rts))

    def test_node_string_result_types(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        rts = res.data_types('nodestring')
        self.assertEqual(1, len(rts))

    def test_long_plot_result_types(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        rts = res.data_types('section')
        self.assertEqual(['water level'], rts)

    def test_timesteps(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        timesteps = res.times()
        self.assertEqual(3073, len(timesteps))
        timesteps = res.times(fmt='absolute')

    def test_maximums(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        mx = res.maximum('Ocean_pt_1', 'h')
        self.assertEqual((1, 2), mx.shape)

    def test_time_series(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        ts = res.time_series('Ocean_pt_1', 'h')
        self.assertEqual((3073, 1), ts.shape)

    def test_long_plot(self):
        nc = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/Cudgen_Tide.nc'
        ns = './tests/fv_bc_tide/Cudgen_Nodestrings_MGA56/2d_ns_Cudgen_004_OceanBoundary_L.shp'
        res = FVBCTide(nc, ns)
        lp = res.section('Ocean', 'h', 12083.9795)
        self.assertEqual((12, 4), lp.shape)

    def test_label_mismatch(self):
        nc = './tests/fv_bc_tide/GoC_Nodestrings_WGS84/GoC_Tide_20221001_20221031_UTC.nc'
        ns = './tests/fv_bc_tide/GoC_Nodestrings_WGS84/2d_ns_North_Sea_ocean_boundary_001_L.shp'
        expected_msgs = ['Boundary labels in netCDF and GIS files do not match. netCDF labels: {}, GIS labels: {\'North_Sea\'}']
        with custom_log_handler.with_filter(expected_msgs) as custom_logger:
            res = FVBCTide(nc, ns, use_local_time=False)
            self.assertEqual(1, custom_logger.msg_count)


class Test_CrossSections(unittest.TestCase):

    def test_load(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        self.assertEqual('1d_xs_EG14_001_L', res.name)
        self.assertEqual(55, res.cross_section_count)
        self.assertFalse(res.has_reference_time)

    def test_ids(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        ids = res.ids()
        self.assertEqual(55, len(ids))

    def test_ids_ctx(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        ids = res.ids('1d_xs_M14_C100.csv')
        self.assertEqual(1, len(ids))
        ids = res.ids('xz')
        self.assertEqual(55, len(ids))

    def test_data_types(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        dtypes = res.data_types()
        self.assertEqual(1, len(dtypes))
        dtypes = res.data_types('section')
        self.assertEqual(1, len(dtypes))

    def test_section(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        df = res.section('1d_xs_M14_C100.csv', None)
        self.assertEqual((30, 2), df.shape)

    def test_section_2(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        df = res.section(['1d_xs_M14_C100.csv', r'../csv/1d_xs_M14_C130.csv:1d_xs_M14_C130'], None)
        self.assertEqual((30, 4), df.shape)

    def test_section_3(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_001_L.shp'
        res = CrossSections(p)
        xs = './tests/cross_sections/csv/1d_xs_M14_C100.csv'
        xs = os.path.abspath(xs)
        df = res.section(xs, None)
        self.assertEqual((30, 2), df.shape)

    def test_section_4(self):
        expected_msgs = [
            r'Cross-Section CSV file not found. Variable in "Source" attribute not resolved: ../csv/1d_xs_<<MODULE>>_C99.csv'
        ]
        with custom_log_handler.with_filter(expected_msgs) as custom_logger:
            p = './tests/cross_sections/gis/1d_xs_EG14_002_L.shp'
            res = CrossSections(p)
            self.assertEqual(1, custom_logger.msg_count)
        self.assertEqual('1d_xs_EG14_002_L', res.name)
        self.assertEqual(55, res.cross_section_count)
        df = res.section('../csv/1d_xs_<<MODULE>>_C99.csv', 'xz')
        self.assertTrue(df.empty)

    def test_section_5(self):
        p = './tests/cross_sections/gis/1d_xs_EG14_003_L.shp'
        res = CrossSections(p)
        df = res.section(r'..\csv\xsdb.csv:1d_xs_M14_C100', 'xz')
        self.assertEqual((30, 2), df.shape)

    def test_section_na(self):
        p = './tests/cross_sections/gis/Murr_1d.gpkg >> 1d_na_Murr'
        res = CrossSections(p)
        df = res.section(r'..\na\na_ABOVE_OLDMAN_0.0_WETLAND.csv:na_ABOVE_OLDMAN_0.0_WETLAND', 'na')
        self.assertEqual((20, 2), df.shape)


class TestDatCrossSections(unittest.TestCase):

    def test_load(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        self.assertEqual('FMT_M01_001', res.name)
        self.assertEqual(51, res.cross_section_count)
        self.assertFalse(res.has_reference_time)

    def test_load_from_driver(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        dat = FMDAT(p)
        res = DATCrossSections(dat.fpath, driver=dat)
        self.assertEqual('FMT_M01_001', res.name)
        self.assertEqual(51, res.cross_section_count)
        for xs in res.cross_sections:
            has_easting_northing = 'easting' in xs.xs.columns and 'northing' in xs.xs.columns
            self.assertTrue(has_easting_northing)

    def test_ids(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        ids = res.ids()
        self.assertEqual(51, len(ids))

    def test_data_types(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        dtypes = res.data_types()
        self.assertEqual(['xz', 'manning n'], dtypes)

        dtypes = res.data_types('FC01.08')
        self.assertEqual(['xz', 'manning n'], dtypes)

        dtypes = res.data_types('section')
        self.assertEqual(['xz', 'manning n'], dtypes)

        dtypes = res.data_types('timeseries')
        self.assertEqual([], dtypes)

    def test_section(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        df = res.section('FC01.08', 'xz')
        self.assertEqual((21, 2), df.shape)

    def test_section_2(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        df = res.section('FC01.08', 'manning n')
        self.assertEqual((21, 2), df.shape)

    def test_section_3(self):
        p = './tests/fm/zzn/FMT_M01_001.dat'
        res = DATCrossSections(p)
        df = res.section('FC01.08', ['xz', 'manning n'])
        self.assertEqual((21, 3), df.shape)


class Test_LP2D(unittest.TestCase):

    def test_load(self):
        p = './tests/lp2d/EG02_012_LP_01_H.csv'
        res = LP2D(p)
        self.assertEqual(['bed level', 'water level', 'max water level'], res.data_types())
        self.assertEqual(181, len(res.times()))
        self.assertEqual(10, len(res.ids()))

        p1 = './tests/lp2d/EG02_012_LP_01_V.csv'
        res = LP2D([p, p1])
        self.assertEqual(['bed level', 'water level', 'velocity', 'max water level', 'max velocity'], res.data_types())
        self.assertEqual(181, len(res.times()))
        self.assertEqual(10, len(res.ids()))

    def test_time_series(self):
        p = './tests/lp2d/EG02_012_LP_01_H.csv'
        res = LP2D(p)
        id_ = res.ids()[0]
        df = res.time_series(id_, 'h')
        self.assertEqual((181, 1), df.shape)

        p1 = './tests/lp2d/EG02_012_LP_01_V.csv'
        res = LP2D([p, p1])
        df = res.time_series(id_, ['h', 'v'])
        self.assertEqual((181, 2), df.shape)

    def test_section(self):
        p = './tests/lp2d/EG02_012_LP_01_H.csv'
        res = LP2D(p)
        df = res.section('EG02_012_LP_01', ['bed level', 'water level', 'max water level'], 1.)
        self.assertEqual((9, 6), df.shape)

    def test_with_gis(self):
        p = './tests/lp2d/EG02_012_LP_01_H.csv'
        gis = './tests/lp2d/2d_lp_EG02_012_L.shp'
        res = LP2D(p, gis)
        self.assertEqual(['bed level', 'water level', 'max water level'], res.data_types())
        self.assertEqual(181, len(res.times()))
        self.assertEqual(10, len(res.ids()))
        self.assertEqual('LP_01', res.ids()[-1])
        self.assertEqual('LP_01_2.07_pnt0', res.ids()[0])
        
        df = res.time_series('LP_01_2.07_pnt0', 'h')
        self.assertEqual((181, 1), df.shape)
        
        df = res.section('LP_01', ['h', 'max h'], 1.)
        self.assertEqual((9, 5), df.shape)
        
    def test_quadtree_output(self):
        p = './tests/lp2d/EG02_012_QDT_LP_01_H.csv'
        res = LP2D(p)
        self.assertEqual(['bed level', 'water level', 'max water level'], res.data_types())
        self.assertEqual(181, len(res.times()))
        self.assertEqual(10, len(res.ids()))
        
        df = res.time_series(res.ids()[0], 'h')
        self.assertEqual((181, 1), df.shape)

        df = res.section('EG02_012_QDT_LP_01', ['bed level', 'h'], 1.0)
        self.assertEqual((9, 5), df.shape)

    def test_maximum(self):
        p = './tests/lp2d/EG02_012_QDT_LP_01_H.csv'
        res = LP2D(p)
        df = res.maximum(res.ids()[0], 'h')
        self.assertEqual((1, 2), df.shape)
        self.assertEqual(49.91, df.iloc[0, 0])
        self.assertEqual(0.95, df.iloc[0, 1])


    def test_add_csv_multi_label(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            src = './tests/lp2d/EG02_012_LP_01_H.csv'
            h2 = os.path.join(tmp, 'EG02_012_LP_02_H.csv')
            shutil.copy(src, h2)
            res = LP2D(src)
            res.add_csv(['./tests/lp2d/EG02_012_LP_01_V.csv', h2])
            self.assertEqual(2, res.node_string_count)
            self.assertEqual(20, len(res.ids()))
            self.assertEqual(['bed level', 'water level', 'velocity', 'max water level', 'max velocity'],
                             res.data_types())
            df = res.section(['EG02_012_LP_01', 'EG02_012_LP_02'], 'h', 1.)
            self.assertEqual((18, 4), df.shape)
            self.assertEqual({0, 1}, set(df['branch_id']))
            expected_msgs = [
                r'File already loaded: tests/lp2d/EG02_012_LP_01_H.csv... skipping',
                r'File already loaded: tests\lp2d\EG02_012_LP_01_H.csv... skipping'
            ]
            with custom_log_handler.with_filter(expected_msgs) as custom_logger:
                res.add_csv(src)  # already loaded - ignored
            self.assertEqual(20, len(res.ids()))

    def test_add_csv_different_simulation(self):
        import shutil
        import tempfile
        gis = './tests/lp2d/2d_lp_EG02_012_L.shp'
        with tempfile.TemporaryDirectory() as tmp:
            other = os.path.join(tmp, 'OTHER_LP_01_V.csv')
            shutil.copy('./tests/lp2d/EG02_012_LP_01_V.csv', other)
            res = LP2D('./tests/lp2d/EG02_012_LP_01_H.csv', gis)
            with self.assertRaises(ValueError):
                res.add_csv(other)
            self.assertEqual(['bed level', 'water level', 'max water level'], res.data_types())

class Test_FilterBy(TestCase):

    def test_parse_and_build(self):
        s = TPC._build_filter_by(['1d'], ['a/b', 'Max'], ['h'])
        self.assertEqual('ids=a%2Fb/Max&resulttype=h&filter=1d', s)
        self.assertEqual((['h', '1d'], ['a/b', 'max']), TPC._parse_filter_by(s))
        self.assertEqual((['h', 'max'], None), TPC._parse_filter_by('h/Max'))

    def test_id_named_as_data_type(self):
        res = TPC('./tests/2016/EG14_001.tpc')
        id_ = res.ids('h')[0]
        res._load()
        df = res.oned_objs
        df.loc[df['id'] == id_, 'id'] = 'Flow'
        ctx, _ = res._filter('ids=Flow&resulttype=h', ignore_excess_filters=True)
        self.assertEqual({'Flow'}, set(ctx['id']))
        self.assertEqual({'water level'}, set(ctx['data_type']))
        self.assertEqual(['Flow'], res.ids('ids=flow&resulttype=h'))

    def test_time_series_id_named_as_data_type(self):
        res = TPC('./tests/2016/EG14_001.tpc')
        res._load()
        id_ = res.ids('h')[0]
        df = res.oned_objs
        df.loc[df['id'] == id_, 'id'] = 'gauge'
        ctx, locations, _ = res._time_series_filter_by('gauge', 'water level')
        self.assertEqual(['gauge'], locations)
        self.assertEqual(['gauge'], ctx['id'].tolist())
