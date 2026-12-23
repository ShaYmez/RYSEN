"""Regression tests for reusing a MASTER while a last-peer reset is pending."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import bridge_master as bm


class TestPendingMasterReset(unittest.TestCase):
    def setUp(self):
        self.peer = (1).to_bytes(4, 'big')
        self.peers = {}
        self.slot = dict(MODE='MASTER', ENABLED=True, PEERS=self.peers,
                         _reset=True, _default_options='TS1_STATIC=91;')
        self.config = dict(SYSTEMS={'slot': self.slot}, _OPTIONS_DIRTY=True)
        self.router = SimpleNamespace(_system='slot', _peers=self.peers)
        self.bridges = {
            str(tg): [dict(SYSTEM='slot', TS=1, TGID=tg.to_bytes(3, 'big'),
                           ACTIVE=True, TO_TYPE=kind, TIMEOUT=600,
                           OFF=[], ON=[], RESET=[], TIMER=0)]
            for tg, kind in ((91, 'OFF'), (92, 'ON'))
        }
        self.rebuild = Mock(side_effect=[RuntimeError('index'), None])
        self.log = Mock()
        scope = patch.dict(vars(bm), CONFIG=self.config, BRIDGES=self.bridges,
                           logger=self.log, rebuild_bridge_index=self.rebuild,
                           _complete_sticky_login_restore=self.restore,
                           selfcare_disconnect=Mock(), _block_peer_active_streams=Mock(),
                           forget_peer_rx_state=Mock(), _sync_peer_sticky_membership=Mock(),
                           effective_master_options=Mock(return_value=None))
        scope.start()
        self.addCleanup(scope.stop)

    def restore(self, system, peer):
        self.assertFalse(self.bridges['92'][0]['ACTIVE'])
        self.bridges['92'][0]['ACTIVE'] = True

    def configure(self, accepted):
        self.peers[self.peer] = dict(CONNECTION='WAITING_CONFIG', SOCKADDR='client')

        def receive(router, data, address):
            if accepted:
                self.peers[self.peer]['CONNECTION'] = 'YES'

        with patch.object(bm.HBSYSTEM, 'master_datagramReceived', receive):
            bm.routerHBP.master_datagramReceived(
                self.router, bm.RPTC + self.peer + bytes(294), 'client')

    def check_retry(self):
        self.assertFalse(self.slot['_reset'])
        self.assertTrue(self.config['_RESET_INDEX_PENDING'])
        self.log.exception.assert_called_once()
        self.assertTrue(self.bridges['91'][0]['ACTIVE'])
        bm.options_config()
        self.assertFalse(self.config.get('_RESET_INDEX_PENDING'))
        bm.options_config()
        self.assertEqual(self.rebuild.call_count, 2)

    def test_login_retries_index_without_clearing_restored_route(self):
        self.configure(True)
        self.check_retry()
        self.assertTrue(self.bridges['92'][0]['ACTIVE'])

    def test_failed_configuration_leaves_cleanup_for_periodic_pass(self):
        self.configure(False)
        self.assertTrue(self.slot['_reset'])
        self.rebuild.assert_not_called()
        self.peers.clear()
        bm.options_config()
        self.assertFalse(self.config['_OPTIONS_DIRTY'])
        self.check_retry()
        self.assertFalse(self.bridges['92'][0]['ACTIVE'])
