"""Exercise the real HBP ingress and forwarding guards, not just peer output."""

from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch

from dmr_utils3 import bptc
from dmr_utils3.utils import bytes_3
from twisted.internet.task import Clock

import bridge
import bridge_master
import nxdn_protocol as nxdn
import ysf_protocol as ysf
from const import HBPF_SLT_VTERM, LC_OPT
from ysf_voice import (
    SILENCE_49, _BURST_BITS, _HEAD_BITS, _TERM_BITS, build_dmrd, lc_payload,
)


@contextmanager
def routed_call(module, mode, source_tg, target_tg):
    """A Homebrew leg and an OpenBridge leg, with network sends captured."""
    clock = Clock()
    clock.advance(100)
    config = {
        'GLOBAL': {'SERVER_ID': (2356).to_bytes(4, 'big'), 'USE_ACL': False,
                   'GEN_STAT_BRIDGES': False},
        'REPORTS': {'REPORT': True},
        'SYSTEMS': {
            'IN': {'MODE': mode, 'SINGLE_MODE': False, 'CALLSIGN': b'MX0SXC',
                   'NXDN_ID': 1272, 'TALKGROUP': 116, 'PEERS': {},
                   'GROUP_HANGTIME': 0, 'ANNOUNCEMENT_LANGUAGE': 'en_US'},
            'OUT': {'MODE': 'OPENBRIDGE', 'ENHANCED_OBP': False, 'USE_ACL': False},
        },
    }
    legs = [
        {'SYSTEM': 'IN', 'TS': 2, 'TGID': bytes_3(source_tg), 'ACTIVE': True,
         'TO_TYPE': 'NONE', 'ON': [], 'OFF': [], 'RESET': []},
        {'SYSTEM': 'OUT', 'TS': 1, 'TGID': bytes_3(target_tg), 'ACTIVE': True},
    ]
    name = str(target_tg)
    index = {(leg['SYSTEM'], leg['TS'], leg['TGID']): {name} for leg in legs}
    with patch.multiple(
            module, create=True, CONFIG=config, BRIDGES={name: legs},
            BRIDGE_IDX=index, SUB_MAP={}, systems={}, _OPENBRIDGE_SYSTEMS={'OUT'},
            subscriber_ids={}, local_subscriber_ids={}, peer_ids={}, talkgroup_ids={},
            _HBP_STREAM_CLAIMS={}, _TERM_TOMBSTONES={}, time=clock.seconds):
        router_type = {'NXDNPEER': module.routerNXDN, 'YSFPEER': module.routerYSF,
                       'MASTER': module.routerHBP}[mode]
        router = router_type('IN', config, Mock())
        out = module.routerOBP('OUT', config, Mock())
        out.send_system = Mock()
        module.systems['OUT'] = out
        module.systems['IN'] = router
        router._schedule = clock.callLater
        yield router, out, clock


class TestBridgeVoiceEnd(unittest.TestCase):
    def assert_over(self, router, out, count):
        packets = [call.args[0] for call in out.send_system.call_args_list]
        self.assertEqual([p[15] for p in packets],
                         [_HEAD_BITS] + [_BURST_BITS[i % 6] for i in range(count)]
                         + [_TERM_BITS])
        self.assertEqual(len({p[16:20] for p in packets}), 1)
        self.assertEqual(router.STATUS[2]['RX_TYPE'], HBPF_SLT_VTERM)
        for endpoint, direction in ((router, b'RX'), (out, b'TX')):
            events = [c.args[0].split(b',')[1:3]
                      for c in endpoint._report.send_bridgeEvent.call_args_list]
            self.assertEqual(events, [[b'START', direction], [b'END', direction]])

    def test_nxdn_unkey_after_c_reaches_openbridge(self):
        with routed_call(bridge, 'NXDNPEER', 9, 23516) as (router, out, clock):
            addr = ('127.0.0.1', 41403)
            # 80 words, padded at unkey to 27 DMR bursts (last one is C).
            with patch('nxdn_voice.time', clock.seconds):
                for i in range(20):
                    voice = nxdn.voice_payload([SILENCE_49] * 4, 4720, 116, i % 4)
                    router.datagramReceived(nxdn.pack_data(
                        4720, 116, nxdn.FLAG_GROUP, voice), addr)
                    for _ in range(8):
                        clock.advance(0.01)
                end = nxdn.signalling_payload(nxdn.MESSAGE_TX_REL, 4720, 116)
                router.datagramReceived(nxdn.pack_data(
                    4720, 116, nxdn.FLAG_GROUP | nxdn.FLAG_END, end), addr)
                clock.advance(1)
            self.assert_over(router, out, 27)

    def test_ysf_silence_after_c_ends_the_same_stream(self):
        with routed_call(bridge, 'YSFPEER', 9, 2350) as (router, out, clock), \
                patch('ysf_voice.monotonic', clock.seconds):
            # Ten words yield A/B/C and one leftover word, dropped on idle.
            for i in range(2):
                voice = ysf.encode_dn_frame([SILENCE_49] * 5, i, 0, 'G4XTZ', 'GB3ABC')
                router.datagramReceived(ysf.pack_ysfd(
                    'GB3ABC', 'G4XTZ', 'ALL', i, False, voice), ('127.0.0.1', 42025))
                for _ in range(10):
                    clock.advance(0.01)
            for _ in range(65):
                clock.advance(0.01)
            self.assert_over(router, out, 3)

    def test_ysf_stall_does_not_restart_an_owned_stream(self):
        for module in (bridge, bridge_master):
            with self.subTest(module=module.__name__), \
                    routed_call(module, 'YSFPEER', 9, 2359) as (router, out, clock), \
                    patch('ysf_voice.monotonic', clock.seconds):
                for i in range(6):
                    voice = ysf.encode_dn_frame([SILENCE_49] * 5, i, 0, 'G4XTZ', 'GB3ABC')
                    router.datagramReceived(ysf.pack_ysfd(
                        'GB3ABC', 'G4XTZ', 'ALL', i, False, voice), None)
                    for _ in range(10):
                        clock.advance(0.01)
                # Both playout and the idle watchdog run late, after the
                # one-second HBP claim expired but before dashboard teardown.
                clock.advance(1.04)
                for _ in range(60):
                    clock.advance(0.01)
                self.assert_over(router, out, 10)
                self.assertFalse(clock.calls)

    def test_openbridge_late_entry_on_c_is_voice_not_a_stale_end(self):
        src, dst, peer = bytes_3(2344669), bytes_3(9), (2356).to_bytes(4, 'big')
        stream = b'\x01\x02\x03\x04'
        term = lc_payload(bptc.encode_terminator_lc(LC_OPT + dst + src), 'VOICE_LC_TERM')
        for module in (bridge, bridge_master):
            with self.subTest(module=module.__name__), \
                    routed_call(module, 'MASTER', 9, 9) as (target, obp, clock):
                target.send_system = Mock()
                obp.STATUS[stream] = {'_fin': True, 'LAST': clock.seconds() - 2}
                for seq, (bits, payload) in enumerate(((_BURST_BITS[2], bytes(33)),
                                                       (_TERM_BITS, term))):
                    packet = build_dmrd(seq, src, dst, peer, 1, bits, stream, payload)
                    obp.dmrd_received(peer, src, dst, seq, 1, 'group', bits >> 4,
                                      bits & 15, stream, packet, b'')
                    self.assertEqual(target.STATUS[2]['TX_TYPE'] == HBPF_SLT_VTERM,
                                     bits == _TERM_BITS)
                    clock.advance(0.06)
                self.assertEqual(target.send_system.call_count, 2)

    def test_dmr_unkey_after_each_voice_position_and_duplicate(self):
        src, dst, peer = bytes_3(5054340), bytes_3(2354), (505434002).to_bytes(4, 'big')
        lc = LC_OPT + dst + src
        header = lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD')
        term = lc_payload(bptc.encode_terminator_lc(lc), 'VOICE_LC_TERM')
        for module in (bridge, bridge_master):
            for count in range(1, 7):
                with self.subTest(module=module.__name__, bursts=count), \
                        routed_call(module, 'MASTER', 2354, 2354) as (router, out, clock):
                    stream = b'\x01\x02\x03\x04'
                    frames = [(_HEAD_BITS, header)]
                    frames.extend((bits, bytes(33)) for bits in _BURST_BITS[:count])
                    frames.append((_TERM_BITS, term))
                    for seq, (bits, payload) in enumerate(frames):
                        packet = build_dmrd(seq, src, dst, peer, 2, bits, stream, payload)
                        args = (peer, src, dst, seq, 2, 'group', bits >> 4,
                                bits & 15, stream, packet)
                        router.dmrd_received(*args)
                        clock.advance(0.06)
                    router.dmrd_received(*args)
                    self.assert_over(router, out, count)
