"""YSF reflector peer: DN framing, AMBE regrouping, and rules TG stamping."""

from pathlib import Path
from tempfile import NamedTemporaryFile
import unittest
from unittest.mock import patch

from dmr_utils3 import bptc
from dmr_utils3.utils import bytes_3
from twisted.internet.task import Clock

from const import LC_OPT
import config
import ysf_protocol as ysf
from ysf_protocol import (
    CSD_COUNT,
    DT_VOICE_FR,
    FI_COMMUNICATION,
    FI_HEADER,
    FI_TERMINATOR,
    FRAME_SYNC,
    RADIO_CODE,
    RADIO_SERIAL,
    RADIO_TEXT,
    bits_to_bytes,
    bytes_to_bits,
    conv_encode,
    crc16,
    decode_dch,
    decode_dn_frame,
    decode_fich,
    decode_header_frame,
    encode_dch,
    encode_dn_frame,
    encode_header_frame,
    encode_fich,
    encode_voice,
    interleave_dibits,
    pack_fich,
    pack_poll,
    pack_unlink,
    pack_ysfd,
    parse_ysfd,
    pn_bits,
)
from ysf_voice import (
    DMR_BURST_S,
    SILENCE_49,
    YSF_FRAME_S,
    YSF_HANG_S,
    YSF_MAX_WORDS,
    YSF_RX_HANG_S,
    YsfPeerMixin,
    _BURST_BITS,
    _HEAD_BITS,
    _TERM_BITS,
    _embed,
    ambe49_to_72,
    ambe72_from_payload,
    ambe72_to_49,
    build_dmrd,
    lc_payload,
    voice_payload,
)

ROOT = Path(__file__).resolve().parents[1]


class _Transport(object):
    def __init__(self, box):
        self.box = box

    def write(self, packet, addr):
        self.box.append(packet)


class _Peer(YsfPeerMixin):
    def __init__(self, subs=None):
        self._system = 'YSF-TEST'
        self._config = {
            'CALLSIGN': b'MX0SXC',
            'RADIO_ID': (2356427).to_bytes(4, 'big'),
            'MASTER_IP': '127.0.0.1',
            'MASTER_SOCKADDR': ('127.0.0.1', 42000),
            'DGID': 0,
            'TS': 2,
            'TGID': 9,
            'STATS': {},
        }
        self._CONFIG = {
            '_SUB_IDS': subs or {2350001: 'M0ABC'},
            '_LOCAL_SUBSCRIBER_IDS': {},
            'GLOBAL': {'PING_TIME': 10, 'MAX_MISSED': 3},
        }
        self.box = []
        self.captured = []
        self.init_ysf()
        self._ysf_immediate = True
        self.transport = _Transport(self.box)

    def dmrd_received(self, *args):
        self.captured.append(args[-1])


def _voice_fr_frame():
    fich = encode_fich(pack_fich(FI_COMMUNICATION, 0, 5, 0, dt=DT_VOICE_FR))
    dch = encode_dch(bytes_to_bits(b'ALL       '))
    bits = bytes_to_bits(FRAME_SYNC) + fich
    for index in range(5):
        bits.extend(dch[index * 40:(index + 1) * 40])
        bits.extend(encode_voice(SILENCE_49))
    return bits_to_bytes(bits)


def _dmrd(seq, kind, payload, stream=b'\x01\x02\x03\x04'):
    src = bytes_3(2350001)
    dst = bytes_3(9)
    peer = (2356427).to_bytes(4, 'big')
    return build_dmrd(seq, src, dst, peer, 2, kind, stream, payload)


class TestYsfProtocol(unittest.TestCase):

    def test_poll_and_unlink_are_14_bytes(self):
        poll = pack_poll('mx0sxc')
        self.assertEqual(poll, b'YSFPMX0SXC    ')
        self.assertEqual(len(pack_unlink('MX0SXC')), 14)
        self.assertTrue(pack_unlink(b'MX0SXC').startswith(b'YSFU'))

    def test_ysfd_round_trip_and_fich_dgid(self):
        ambe = [(index * 3) & 1 for index in range(49)]
        frame = encode_dn_frame([ambe] * 5, 2, 7, 'M0ABC', 'MX0SXC')
        packet = pack_ysfd('MX0SXC', 'M0ABC', 'ALL', 4, True, frame)
        self.assertEqual(len(packet), 155)
        parsed = parse_ysfd(packet)
        self.assertTrue(parsed['end'])
        self.assertEqual(parsed['seq'], 4)
        self.assertEqual(parsed['source'], b'M0ABC     ')
        decoded = decode_dn_frame(parsed['frame'])
        self.assertEqual(decoded['fich']['dt'], 2)
        self.assertEqual(decoded['fich']['dgid'], 7)
        self.assertEqual(decoded['fich']['fn'], 2)
        self.assertEqual(decoded['ambes'], [ambe] * 5)
        self.assertIsNotNone(decoded['dch'])

    def test_fich_without_dgid_disables_squelch_code(self):
        fich = decode_fich(encode_fich(pack_fich(FI_COMMUNICATION, 0, 5, 0)))
        self.assertEqual(fich['sql'], 1)
        self.assertEqual(fich['dgid'], 0)

    def test_voice_fr_has_no_dn_ambe(self):
        decoded = decode_dn_frame(_voice_fr_frame())
        self.assertEqual(decoded['fich']['dt'], DT_VOICE_FR)
        self.assertIsNone(decoded['ambes'])

    def test_dn_padding_bit_is_not_an_audio_integrity_check(self):
        words = [[(i + j) % 2 for j in range(49)] for i in range(5)]
        frame = encode_dn_frame(words, 0, 0, 'M0ABC', 'GB3ABC')
        for slot in range(5):
            damaged = bytearray(frame)
            # Last bit of each 18-byte DCH + VCH block is not AMBE data.
            damaged[30 + slot * 18 + 17] ^= 1
            decoded = decode_dn_frame(damaged, include_dch=False)
            self.assertEqual(decoded['ambes'], words)
            self.assertIsNone(decoded['dch'])

    def test_dch_whitens_the_callsign_before_the_crc(self):
        info = bytes_to_bits(b'M0ABC     ')
        whitened = [bit ^ mask for bit, mask in zip(info, pn_bits(80))]
        coded = conv_encode(whitened + crc16(whitened))
        expect = ysf._dibits_to_bits(
            interleave_dibits(ysf._bits_to_dibits(coded), 5, 20))
        self.assertEqual(encode_dch(info), expect)
        self.assertEqual(bits_to_bytes(decode_dch(expect)), b'M0ABC     ')
        self.assertNotEqual(crc16(info), crc16(whitened))

    def test_outbound_csd_names_the_radio_systemx(self):
        silence = [SILENCE_49] * 5
        remark = encode_dn_frame(silence, 4, 0, 'M0ABC', 'MX0SXC')
        decoded = decode_dn_frame(remark)
        self.assertEqual(decoded['fich']['fn'], 4)
        self.assertEqual(decoded['fich']['ft'], CSD_COUNT - 1)
        self.assertEqual(bits_to_bytes(decoded['dch']), b'SYSTEMX   ')
        serial = encode_dn_frame(silence, 5, 0, 'M0ABC', 'MX0SXC')
        self.assertEqual(
            bits_to_bytes(decode_dn_frame(serial)['dch']),
            b'MX0SX' + RADIO_SERIAL)
        radio = encode_dn_frame(silence, 6, 0, 'M0ABC', 'MX0SXC')
        block = bits_to_bytes(decode_dn_frame(radio)['dch'])
        self.assertEqual(block[4], RADIO_CODE)
        self.assertNotEqual(block[4], 0x2B)
        self.assertEqual(block[5], 0x03)
        self.assertEqual(block[6], sum(block[:6]) & 0xFF)
        self.assertTrue(RADIO_TEXT.startswith(b'SYSTEMX'))

    def test_header_frame_carries_both_callsign_blocks(self):
        frame = encode_header_frame('ALL', 'M0ABC', 'MX0SXC', 'M0ABC', 0)
        self.assertEqual(len(frame), 120)
        decoded = decode_header_frame(frame)
        self.assertEqual(decoded['fich']['fi'], FI_HEADER)
        self.assertEqual(decoded['fich']['ft'], CSD_COUNT - 1)
        self.assertEqual(decoded['csd1'], b'ALL       M0ABC     ')
        self.assertEqual(decoded['csd2'], b'MX0SXC    M0ABC     ')


class TestYsfVoice(unittest.TestCase):

    def test_silence_survives_dmr_and_dn_packing(self):
        word = ambe49_to_72(SILENCE_49)
        self.assertEqual(word.hex(), 'acaa40200044408080')
        payload = voice_payload([word, word, word], _embed(0, None))
        self.assertEqual(len(payload), 33)
        for extracted in ambe72_from_payload(payload):
            self.assertEqual(ambe72_to_49(extracted), SILENCE_49)

    def test_five_dn_words_become_dmr_on_tg9_slot2(self):
        peer = _Peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        packet = pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, True, frame)
        peer.ysf_datagram_received(packet, ('127.0.0.1', 42000))
        self.assertGreaterEqual(len(peer.captured), 3)
        for burst in peer.captured:
            self.assertEqual(burst[:4], b'DMRD')
            self.assertEqual(burst[8:11], bytes_3(9))
            self.assertEqual(burst[15] & 0x80, 0x80)
            self.assertEqual(int.from_bytes(burst[5:8], 'big'), 2350001)
            self.assertEqual(len(burst), 55)
        self.assertEqual(peer.captured[0][15] & 0x2F, _HEAD_BITS)
        self.assertEqual(peer.captured[-1][15] & 0x2F, _TERM_BITS)

    def test_unknown_callsign_uses_radio_id(self):
        peer = _Peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'N0CALL', 'MX0SXC')
        packet = pack_ysfd('GB3ABC', 'N0CALL', 'ALL', 1, True, frame)
        peer.ysf_datagram_received(packet, ('127.0.0.1', 42000))
        self.assertEqual(int.from_bytes(peer.captured[0][5:8], 'big'), 2356427)

    def test_own_gateway_and_voice_fr_are_not_bridged(self):
        peer = _Peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        own = pack_ysfd('MX0SXC', 'M0ABC', 'ALL', 1, True, frame)
        peer.ysf_datagram_received(own, ('127.0.0.1', 42000))
        foreign = pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, False, _voice_fr_frame())
        peer.ysf_datagram_received(foreign, ('127.0.0.1', 42000))
        self.assertEqual(peer.captured, [])

    def test_voice_fr_end_does_not_close_a_dn_call(self):
        peer = _Peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        dn = pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, False, frame)
        peer.ysf_datagram_received(dn, ('127.0.0.1', 42000))
        held = len(peer.captured)
        self.assertGreater(held, 0)
        self.assertTrue(peer._rx_open)
        voice_fr = pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 2, True, _voice_fr_frame())
        peer.ysf_datagram_received(voice_fr, ('127.0.0.1', 42000))
        self.assertEqual(len(peer.captured), held)
        self.assertTrue(peer._rx_open)
        self.assertFalse(peer._rx_ending)
        self.assertNotEqual(peer.captured[-1][15] & 0x2F, _TERM_BITS)

    def test_dn_terminator_without_the_end_bit_closes_the_call(self):
        peer = _Peer()
        voice = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, False, voice),
            ('127.0.0.1', 42000))
        self.assertTrue(peer._rx_open)
        term = encode_dn_frame(
            [SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC', fi=FI_TERMINATOR)
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 2, False, term),
            ('127.0.0.1', 42000))
        self.assertFalse(peer._rx_open)
        self.assertEqual(peer.captured[-1][15] & 0x2F, _TERM_BITS)

    def _paced_peer(self, lateness=0):
        clock = Clock()
        timer = patch('ysf_voice.monotonic', clock.seconds)
        timer.start()
        self.addCleanup(timer.stop)
        peer = _Peer()
        peer._ysf_immediate = False
        peer._schedule = lambda delay, cb: clock.callLater(delay + lateness, cb)
        return peer, clock

    def _advance_to(self, clock, when):
        # Run intervening callbacks at their scheduled times, not in one batch.
        while clock.calls and clock.calls[0].getTime() <= when:
            clock.advance(clock.calls[0].getTime() - clock.seconds())
        clock.advance(when - clock.seconds())

    def test_receive_hang_sends_a_dmr_terminator_when_the_reflector_stops(self):
        peer, clock = self._paced_peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, False, frame),
            ('127.0.0.1', 42000))
        self._advance_to(clock, YSF_RX_HANG_S - 0.01)
        self.assertTrue(peer._rx_open)
        self.assertNotEqual(peer.captured[-1][15] & 0x2F, _TERM_BITS)
        self.assertEqual(len(peer._rx_q), 2)
        self.assertLess(YSF_RX_HANG_S, 1.0)
        before = len(peer.captured)
        self._advance_to(clock, YSF_RX_HANG_S)
        self.assertEqual(len(peer.captured), before + 1)
        self.assertFalse(peer._rx_open)
        self.assertEqual(peer.captured[-1][15] & 0x2F, _TERM_BITS)

    def test_end_while_the_pacer_is_armed_closes_before_more_voice(self):
        peer, clock = self._paced_peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'MX0SXC')
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 1, False, frame),
            ('127.0.0.1', 42000))
        self.assertTrue(peer._rx_open)
        self._advance_to(clock, 0.1)
        old_stream = peer._rx_stream
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 2, True, frame),
            ('127.0.0.1', 42000))
        self.assertTrue(peer._rx_ending)
        self._advance_to(clock, 0.2)
        peer.ysf_datagram_received(
            pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 3, False, frame),
            ('127.0.0.1', 42000))
        self.assertEqual(peer.captured[-2][15] & 0x2F, _TERM_BITS)
        self.assertEqual(peer.captured[-2][16:20], old_stream)
        self.assertEqual(peer.captured[-1][15] & 0x2F, _HEAD_BITS)
        self.assertNotEqual(peer._rx_stream, old_stream)
        self.assertTrue(peer._rx_open)
        self.assertFalse(peer._rx_ending)
        self._advance_to(clock, 1.0)
        self.assertEqual([p[16:20] for p in peer.captured if p[15] & 0x3F == _TERM_BITS],
                         [old_stream, peer._rx_stream])

    def test_minute_each_way_absorbs_jitter_without_drift_or_a_tail_burst(self):
        # A relative clock loses nearly three seconds of DMR playout here.
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        end = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC', fi=FI_TERMINATOR)
        word = ambe49_to_72(SILENCE_49)
        payload = voice_payload([word] * 3, _embed(0, None))
        for rx in (True, False):
            with self.subTest(direction='YSF to DMR' if rx else 'DMR to YSF'):
                peer, clock = self._paced_peer(lateness=0.003)
                times = []
                if rx:
                    peer.dmrd_received = lambda *args: times.append(clock.seconds())
                else:
                    peer._write = lambda packet: times.append(clock.seconds())
                for i in range(600 if rx else 1000):
                    delay = 0.025 if i % 7 == 4 else 0
                    self._advance_to(clock, i * (YSF_FRAME_S if rx else DMR_BURST_S) + delay)
                    if rx:
                        peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', i, False, frame), None)
                    else:
                        peer.send_system(_dmrd(i, _BURST_BITS[i % 6], payload))
                self._advance_to(clock, 60)
                if rx:
                    peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 600, True, end), None)
                else:
                    peer.send_system(_dmrd(1000, _TERM_BITS, bytes(33)))
                self._advance_to(clock, 60.2)
                self.assertFalse(clock.calls)
                self.assertEqual(len(times), (1000 if rx else 600) + 2)
                for a, b in zip(times[1:], times[2:]):
                    self.assertAlmostEqual(b - a, DMR_BURST_S if rx else YSF_FRAME_S, places=5)

    def test_backlog_is_bounded_and_paced_after_a_stall(self):
        peer, clock = self._paced_peer()
        frame = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        for i in range(12):
            peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', i, i == 11, frame), None)
        self.assertEqual(len(peer._rx_q), YSF_MAX_WORDS)
        self.assertEqual(len(peer.captured), 1)  # header only
        clock.advance(0.25)
        self.assertEqual(len(peer.captured), 2)
        self._advance_to(clock, 0.6)
        self.assertEqual(len(peer.captured), 2 + YSF_MAX_WORDS // 3)
        self.assertEqual(peer.captured[-1][15] & 0x3F, _TERM_BITS)
        self.assertFalse(clock.calls)

    def _marked_over(self, rx, arrivals, start=0):
        """Check the actual audio, including padding and order, not just counts."""
        peer, clock = self._paced_peer()
        words = [[int(b) for b in format(i + 1, '049b')] for i in range(60)]
        step = YSF_FRAME_S if rx else DMR_BURST_S
        for when, i in sorted(arrivals):
            self._advance_to(clock, when)
            if rx:
                frame = encode_dn_frame(words[5*i:5*i+5], i, 0, 'M0ABC', 'GB3ABC')
                peer.datagramReceived(pack_ysfd(
                    'GB3ABC', 'M0ABC', 'ALL', start + i, False, frame), None)
            else:
                payload = voice_payload(
                    [ambe49_to_72(w) for w in words[3*i:3*i+3]], _embed(i % 6, None))
                peer.send_system(_dmrd(start + i, _BURST_BITS[i % 6], payload))
        self._advance_to(clock, 1.2)
        if rx:
            term = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC', fi=FI_TERMINATOR)
            peer.datagramReceived(pack_ysfd(
                'GB3ABC', 'M0ABC', 'ALL', start + 12, True, term), None)
        else:
            peer.send_system(_dmrd(start + 20, _TERM_BITS, bytes(33)))
        self._advance_to(clock, 1.2 + 2 * step + 0.001)
        self.assertFalse(clock.calls)
        if rx:
            self.assertEqual(peer.captured[-1][15] & 0x3F, _TERM_BITS)
            actual = [ambe72_to_49(w) for packet in peer.captured[1:-1]
                      for w in ambe72_from_payload(packet[20:53])]
        else:
            self.assertTrue(parse_ysfd(peer.box[-1])['end'])
            actual = [w for packet in peer.box[1:-1]
                      for w in decode_dn_frame(parse_ysfd(packet)['frame'])['ambes']]
        self.assertEqual(actual, words)

    def test_late_dmr_burst_does_not_insert_mid_over_silence(self):
        for delay in (0.041, 0.055, 0.059):
            with self.subTest(delay=delay):
                self._marked_over(False, [
                    (i * DMR_BURST_S + (delay if i % 5 == 3 else 0), i)
                    for i in range(20)])

    def test_dmr_clock_skew_does_not_exhaust_grace_or_overflow(self):
        words = [[int(b) for b in format(i + 1, '049b')] for i in range(15)]
        payloads = [voice_payload([ambe49_to_72(w) for w in words[i:i+3]], _embed(0, None))
                    for i in range(0, 15, 3)]
        for rate in (1.001, 0.999):
            with self.subTest(rate=rate):
                peer, clock = self._paced_peer()
                received = []
                peer._write_dn = received.extend
                for i in range(3000):
                    self._advance_to(clock, i * DMR_BURST_S * rate)
                    peer.send_system(_dmrd(i, _BURST_BITS[i % 6], payloads[i % 5]))
                self._advance_to(clock, 180 * rate)
                peer.send_system(_dmrd(3000, _TERM_BITS, bytes(33)))
                self._advance_to(clock, 180 * rate + 0.25)
                self.assertEqual(received, words * 600)
                self.assertTrue(parse_ysfd(peer.box[-1])['end'])
                self.assertFalse(clock.calls)

    def test_slow_reflector_does_not_repeat_short_dmr_bursts_after_underrun(self):
        peer, clock = self._paced_peer()
        times = []
        peer.dmrd_received = lambda *args: times.append(clock.seconds())
        voice = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        for i in range(30):
            self._advance_to(clock, i * YSF_FRAME_S * 1.025)
            peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', i, False, voice), None)
        self._advance_to(clock, 4)
        self.assertEqual(len(times), 52)
        for a, b in zip(times[1:-2], times[2:-1]):
            self.assertGreaterEqual(b - a, DMR_BURST_S - 0.00001)
        self.assertFalse(clock.calls)

    def test_adjacent_swap_and_duplicate_in_both_directions_at_wrap(self):
        for rx, count, step, wrap in ((True, 12, YSF_FRAME_S, 128),
                                      (False, 20, DMR_BURST_S, 256)):
            with self.subTest(rx=rx):
                arrivals = [(i * step + (step + 0.010 if i == 3 else 0), i)
                            for i in range(count)]
                arrivals.append((7 * step + 0.005, 7))
                self._marked_over(rx, arrivals, start=wrap - 4)

    def test_dmr_grace_cancelled_by_handover(self):
        peer, clock = self._paced_peer()
        payload = voice_payload([ambe49_to_72(SILENCE_49)] * 3, _embed(0, None))
        peer.send_system(_dmrd(0, _BURST_BITS[0], payload))
        self._advance_to(clock, 0.125)
        self.assertTrue(peer._tx_grace.active())
        peer.send_system(_dmrd(0, _HEAD_BITS, bytes(33), stream=b'NEXT'))
        self._advance_to(clock, 0.2)
        self.assertEqual([parse_ysfd(p)['end'] for p in peer.box], [False, False, True, False])
        self.assertIsNone(peer._tx_grace)

    def test_rx_reorder_timeout_and_other_callers_late_end(self):
        peer, clock = self._paced_peer()
        voice = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        end = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'G4XTZ', 'GB3ABC', fi=FI_TERMINATOR)
        for when, seq in ((0, 0), (0.2, 2), (0.23, 1), (0.3, 3)):
            self._advance_to(clock, when)
            peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', seq, False, voice), None)
        peer.datagramReceived(pack_ysfd('GB3ABC', 'G4XTZ', 'ALL', 4, True, end), None)
        self.assertFalse(peer._rx_ending)
        self._advance_to(clock, 1.1)
        self.assertEqual(len(peer.captured), 7)  # header, 15 words, terminator
        self.assertFalse(clock.calls)

    def test_shared_callsign_index_is_reused_after_alias_reload(self):
        peer = _Peer()
        for ident in (2350002, 2350003):
            peer._CONFIG['_SUB_CALL'] = {'M0ABC': ident}
            self.assertIs(peer._index(), peer._CONFIG['_SUB_CALL'])

    def test_repeated_final_voice_does_not_open_a_second_call(self):
        peer, clock = self._paced_peer()
        voice = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        final = pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 2, True, voice)
        for when in (0, 0.005):
            self._advance_to(clock, when)
            peer.datagramReceived(final, None)
        self._advance_to(clock, 1)
        self.assertEqual([p[15] & 0x3F for p in peer.captured],
                         [_HEAD_BITS, _BURST_BITS[0], _BURST_BITS[1], _TERM_BITS])
        self.assertFalse(clock.calls)

    def test_fixed_ysf_counter_preserves_repeated_silence(self):
        peer, clock = self._paced_peer()
        voice = encode_dn_frame([SILENCE_49] * 5, 0, 0, 'M0ABC', 'GB3ABC')
        for i in range(3):
            self._advance_to(clock, i * YSF_FRAME_S)
            peer.datagramReceived(pack_ysfd('GB3ABC', 'M0ABC', 'ALL', 0, i == 2, voice), None)
        self._advance_to(clock, 1)
        self.assertEqual(len(peer.captured), 7)
        self.assertFalse(clock.calls)

    def test_header_without_voice_expires_on_the_reflector(self):
        peer, clock = self._paced_peer()
        peer.send_system(_dmrd(0, _HEAD_BITS, bytes(33)))
        self._advance_to(clock, YSF_HANG_S)
        self.assertIsNone(peer._tx_stream)
        self.assertEqual([parse_ysfd(p)['end'] for p in peer.box], [False, True])

    def test_lost_dmr_end_does_not_replay_the_last_word_at_hang(self):
        peer, clock = self._paced_peer()
        word = ambe49_to_72(SILENCE_49)
        for i in range(2):
            self._advance_to(clock, i * DMR_BURST_S)
            payload = voice_payload([word] * 3, _embed(i, None))
            peer.send_system(_dmrd(i, _BURST_BITS[i], payload))
        self._advance_to(clock, 0.25)
        self.assertEqual(len(peer.box), 3)  # header, full frame, padded tail
        self.assertFalse(peer._tx_q)
        self._advance_to(clock, 1)
        self.assertEqual([parse_ysfd(p)['end'] for p in peer.box], [False] * 3 + [True])
        self.assertFalse(clock.calls)

    def test_dmr_handover_does_not_burst_or_leak_the_old_queue(self):
        peer, clock = self._paced_peer()
        word = ambe49_to_72(SILENCE_49)
        for i in range(12):
            payload = voice_payload([word] * 3, _embed(i % 6, None))
            peer.send_system(_dmrd(i, _BURST_BITS[i % 6], payload))
        self.assertEqual(len(peer._tx_q), YSF_MAX_WORDS)
        peer.send_system(_dmrd(12, _TERM_BITS, bytes(33)))
        peer.send_system(_dmrd(0, _HEAD_BITS, bytes(33), stream=b'NEXT'))
        self.assertEqual([parse_ysfd(p)['end'] for p in peer.box], [False, False, True, False])
        self.assertFalse(peer._tx_q)
        self._advance_to(clock, 0.3)
        self.assertEqual(len(peer.box), 4)
        self.assertEqual(peer._tx_stream, b'NEXT')

    def test_disconnected_reflector_is_resolved_again(self):
        peer = _Peer()
        stats = peer._config['STATS']
        stats['CONNECTION'] = 'NO'
        stats['DNS_TIME'] = 0
        peer._config['_MASTER_IP'] = 'ysf.example.net'
        peer._config['MASTER_IP'] = '1.2.3.4'
        peer._config['MASTER_PORT'] = 42000
        peer._config['MASTER_SOCKADDR'] = ('1.2.3.4', 42000)
        seen = []

        def resolve(host):
            seen.append(host)
            return '9.9.9.9'

        peer._ysf_resolve = resolve
        peer.ysf_maintenance_loop()
        self.assertEqual(seen, ['ysf.example.net'])
        self.assertEqual(peer._config['MASTER_IP'], '9.9.9.9')
        self.assertEqual(peer._config['MASTER_SOCKADDR'], ('9.9.9.9', 42000))
        peer.ysf_maintenance_loop()
        self.assertEqual(seen, ['ysf.example.net'])

        stats['CONNECTION'] = 'YES'
        stats['LAST_PING_ACK_TIME'] = 10 ** 12
        stats['DNS_TIME'] = 0
        peer._config['MASTER_IP'] = '1.2.3.4'
        peer.ysf_maintenance_loop()
        self.assertEqual(seen, ['ysf.example.net'])
        self.assertEqual(peer._config['MASTER_IP'], '1.2.3.4')

    def test_poll_ack_stamps_connected_and_logs_link(self):
        peer = _Peer()
        with self.assertLogs('ysf_voice', level='INFO') as caught:
            peer.ysf_datagram_received(pack_poll('GB7ABC'), ('127.0.0.1', 42000))
        self.assertEqual(
            caught.output,
            ['INFO:ysf_voice:(YSF-TEST) YSF reflector logged in 127.0.0.1:42000'])
        stats = peer._config['STATS']
        self.assertEqual(stats['CONNECTION'], 'YES')
        self.assertTrue(stats['CONNECTED'])
        first = stats['CONNECTED']
        peer.ysf_datagram_received(pack_poll('GB7ABC'), ('127.0.0.1', 42000))
        self.assertEqual(stats['CONNECTED'], first)

    def test_dmr_bursts_regroup_into_ysfd(self):
        peer = _Peer()
        src = bytes_3(2350001)
        dst = bytes_3(9)
        lc = b''.join((LC_OPT, dst, src))
        header = _dmrd(0, _HEAD_BITS, lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD'))
        word = ambe49_to_72(SILENCE_49)
        bursts = []
        for position in range(2):
            payload = voice_payload([word, word, word], _embed(position, None))
            bursts.append(_dmrd(position + 1, _BURST_BITS[position], payload))
        term = _dmrd(3, _TERM_BITS, lc_payload(bptc.encode_terminator_lc(lc), 'VOICE_LC_TERM'))
        for packet in [header] + bursts + [term]:
            peer.ysf_send_system(packet)
        self.assertEqual(len(peer.box), 4)
        opened = parse_ysfd(peer.box[0])
        voice = parse_ysfd(peer.box[1])
        tail = parse_ysfd(peer.box[2])
        closing = parse_ysfd(peer.box[3])
        self.assertEqual(decode_header_frame(opened['frame'])['fich']['fi'], FI_HEADER)
        self.assertFalse(opened['end'])
        self.assertEqual(voice['source'], b'M0ABC     ')
        self.assertEqual(voice['gateway'], b'MX0SXC    ')
        self.assertEqual(decode_dn_frame(voice['frame'])['ambes'], [SILENCE_49] * 5)
        # The sixth AMBE word is flushed with silence, then a terminator.
        self.assertFalse(tail['end'])
        self.assertEqual(decode_dn_frame(tail['frame'])['ambes'], [SILENCE_49] * 5)
        self.assertTrue(closing['end'])
        self.assertEqual(decode_dn_frame(closing['frame'])['fich']['fi'], FI_TERMINATOR)

    def test_new_stream_flushes_the_previous_one_immediately(self):
        peer, clock = self._paced_peer()

        src = bytes_3(2350001)
        dst = bytes_3(9)
        lc = b''.join((LC_OPT, dst, src))
        word = ambe49_to_72(SILENCE_49)
        header = _dmrd(
            0, _HEAD_BITS,
            lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD'))
        payload = voice_payload([word, word, word], _embed(0, None))
        burst = _dmrd(1, _BURST_BITS[0], payload)
        peer.ysf_send_system(header)
        peer.ysf_send_system(burst)
        self.assertEqual(len(peer.box), 1)
        self.assertEqual(
            decode_header_frame(parse_ysfd(peer.box[0])['frame'])['fich']['fi'],
            FI_HEADER)
        timer = peer._tx_timer
        nxt = _dmrd(
            0, _HEAD_BITS,
            lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD'),
            stream=b'\x0a\x0b\x0c\x0d')
        peer.ysf_send_system(nxt)
        self.assertFalse(timer.active())
        self.assertIsNone(peer._tx_timer)
        # Old voice, its terminator, then the new stream's header.
        self.assertEqual(len(peer.box), 4)
        flushed = parse_ysfd(peer.box[2])
        self.assertTrue(flushed['end'])
        self.assertEqual(flushed['source'], b'M0ABC     ')
        self.assertEqual(
            decode_header_frame(parse_ysfd(peer.box[3])['frame'])['fich']['fi'],
            FI_HEADER)
        self.assertEqual(peer._tx_stream, b'\x0a\x0b\x0c\x0d')
        self.assertFalse(peer._tx_ending)

    def test_terminator_after_full_group_sets_the_end_bit(self):
        peer = _Peer()
        src = bytes_3(2350001)
        dst = bytes_3(9)
        lc = b''.join((LC_OPT, dst, src))
        word = ambe49_to_72(SILENCE_49)
        header = _dmrd(
            0, _HEAD_BITS,
            lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD'))
        peer.ysf_send_system(header)
        for position in range(5):
            payload = voice_payload([word, word, word], _embed(position % 6, None))
            peer.ysf_send_system(_dmrd(position + 1, _BURST_BITS[position % 6], payload))
        self.assertEqual(len(peer.box), 4)
        self.assertFalse(any(parse_ysfd(packet)['end'] for packet in peer.box))
        term = _dmrd(
            6, _TERM_BITS,
            lc_payload(bptc.encode_terminator_lc(lc), 'VOICE_LC_TERM'))
        peer.ysf_send_system(term)
        self.assertEqual(len(peer.box), 5)
        closing = parse_ysfd(peer.box[-1])
        self.assertTrue(closing['end'])
        self.assertEqual(decode_dn_frame(closing['frame'])['fich']['fi'], FI_TERMINATOR)
        self.assertIsNone(peer._tx_stream)

    def test_header_only_terminator_sets_the_end_bit(self):
        peer = _Peer()
        src = bytes_3(2350001)
        dst = bytes_3(9)
        lc = b''.join((LC_OPT, dst, src))
        peer.ysf_send_system(_dmrd(
            0, _HEAD_BITS,
            lc_payload(bptc.encode_header_lc(lc), 'VOICE_LC_HEAD')))
        self.assertEqual(len(peer.box), 1)
        self.assertFalse(parse_ysfd(peer.box[0])['end'])
        peer.ysf_send_system(_dmrd(
            1, _TERM_BITS,
            lc_payload(bptc.encode_terminator_lc(lc), 'VOICE_LC_TERM')))
        self.assertEqual(len(peer.box), 2)
        self.assertTrue(parse_ysfd(peer.box[1])['end'])
        self.assertEqual(
            decode_dn_frame(parse_ysfd(peer.box[1])['frame'])['fich']['fi'],
            FI_TERMINATOR)
        peer.ysf_send_system(_dmrd(
            2, _TERM_BITS,
            lc_payload(bptc.encode_terminator_lc(lc), 'VOICE_LC_TERM')))
        self.assertEqual(len(peer.box), 2)

    def test_nonzero_dgid_drops_other_rooms(self):
        peer = _Peer()
        peer._config['DGID'] = 7
        match = pack_ysfd(
            'GB3ABC', 'M0ABC', 'ALL', 1, False,
            encode_dn_frame([SILENCE_49] * 5, 0, 7, 'M0ABC', 'MX0SXC'))
        other = pack_ysfd(
            'GB3ABC', 'M0ABC', 'ALL', 2, True,
            encode_dn_frame([SILENCE_49] * 5, 0, 3, 'M0ABC', 'MX0SXC'))
        peer.ysf_datagram_received(match, ('127.0.0.1', 42000))
        held = len(peer.captured)
        self.assertGreater(held, 0)
        self.assertTrue(peer._rx_open)
        peer.ysf_datagram_received(other, ('127.0.0.1', 42000))
        self.assertEqual(len(peer.captured), held)
        self.assertTrue(peer._rx_open)
        self.assertFalse(peer._rx_ending)

        open_room = _Peer()
        foreign = pack_ysfd(
            'GB3ABC', 'M0ABC', 'ALL', 1, True,
            encode_dn_frame([SILENCE_49] * 5, 0, 7, 'M0ABC', 'MX0SXC'))
        open_room.ysf_datagram_received(foreign, ('127.0.0.1', 42000))
        self.assertGreater(len(open_room.captured), 0)


class TestYsfConfig(unittest.TestCase):

    def test_stanza_parses_without_homebrew_fields(self):
        content = '''
[GLOBAL]
PATH: ./
PING_TIME: 10
MAX_MISSED: 3
USE_ACL: True
REG_ACL: DENY:0-100000
SUB_ACL: DENY:0-100000
TGID_TS1_ACL: PERMIT:ALL
TGID_TS2_ACL: PERMIT:ALL
GEN_STAT_BRIDGES: True
ALLOW_NULL_PASSPHRASE: True
ANNOUNCEMENT_LANGUAGES:
SERVER_ID: 0
DATA_GATEWAY: False
VALIDATE_SERVER_IDS: False

[REPORTS]
REPORT: False
REPORT_INTERVAL: 30
REPORT_PORT: 4321
REPORT_CLIENTS: *

[LOGGER]
LOG_FILE:
LOG_HANDLERS: console-timed
LOG_LEVEL: INFO
LOG_NAME: RYSEN

[ALIASES]
TRY_DOWNLOAD: False
PATH: ./json/
PEER_FILE: peer_ids.json
SUBSCRIBER_FILE: subscriber_ids.json
LOCAL_SUBSCRIBER_FILE: local_subscriber_ids.json
TGID_FILE: talkgroup_ids.json
PEER_URL: http://127.0.0.1/peer_ids.json
SUBSCRIBER_URL: http://127.0.0.1/subscriber_ids.json
TGID_URL: http://127.0.0.1/talkgroup_ids.json
SERVER_ID_URL: http://127.0.0.1/server_ids.tsv
SERVER_ID_FILE: server_ids.tsv
STALE_DAYS: 14
SUB_MAP_FILE: sub_map.pkl

[YSF-ROOM]
MODE: YSFPEER
ENABLED: True
IP:
PORT: 54300
MASTER_IP: 127.0.0.1
MASTER_PORT: 42000
CALLSIGN: MX0SXC
RADIO_ID: 2356427
DESCRIPTION: Room
'''
        with NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.cfg', delete=False) as handle:
            handle.write(content)
            path = Path(handle.name)
        try:
            parsed = config.build_config(str(path))
        finally:
            path.unlink(missing_ok=True)
        system = parsed['SYSTEMS']['YSF-ROOM']
        self.assertEqual(system['MODE'], 'YSFPEER')
        self.assertEqual(system['IP'], '')
        self.assertEqual(system['CALLSIGN'], b'MX0SXC    ')
        self.assertEqual(system['DGID'], 0)
        self.assertEqual(system['MASTER_SOCKADDR'], ('127.0.0.1', 42000))
        self.assertEqual(int.from_bytes(system['RADIO_ID'], 'big'), 2356427)

    def test_both_bridges_construct_a_ysf_router(self):
        for name in ('bridge.py', 'bridge_master.py'):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertIn("['MODE'] == 'YSFPEER'", text)
            self.assertIn('routerYSF(', text)
        from bridge import routerYSF as bridge_router
        from bridge_master import routerYSF as master_router
        cfg = {
            'SYSTEMS': {
                'YSF-ROOM': {
                    'MODE': 'YSFPEER',
                    'CALLSIGN': b'MX0SXC    ',
                    'RADIO_ID': (2356427).to_bytes(4, 'big'),
                    'MASTER_IP': '127.0.0.1',
                    'MASTER_SOCKADDR': ('127.0.0.1', 42000),
                    'DGID': 0,
                    'TS': 2,
                    'TGID': 9,
                    'STATS': {},
                    'ANNOUNCEMENT_LANGUAGE': 'en_GB',
                    'USE_ACL': False,
                    'GROUP_HANGTIME': 5,
                },
            },
        }
        for cls in (bridge_router, master_router):
            router = cls('YSF-ROOM', cfg, None)
            self.assertEqual(router.datagramReceived, router.ysf_datagram_received)
            self.assertEqual(router.send_system, router.ysf_send_system)
            self.assertIn(1, router.STATUS)
            self.assertIn(2, router.STATUS)


if __name__ == '__main__':
    unittest.main()
