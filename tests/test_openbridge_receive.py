"""Exercise Twisted's UDP read loop with a backlog on one OpenBridge link."""
from collections import deque
import errno
import unittest

from twisted.internet.udp import Port

from tests.test_rssi_passthrough import dmrd_packet, openbridge


class QueuedSocket:
    def __init__(self, packets):
        self.pending = deque(packets)

    def recvfrom(self, size):
        if not self.pending:
            raise BlockingIOError(errno.EWOULDBLOCK, 'empty')
        packet, addr = self.pending.popleft()
        return packet[:size], addr


def receiving_port(version, count, received):
    bridge = openbridge(version)
    bridge._config['ENHANCED_OBP'] = False  # No periodic keepalives in this test.
    frame = dmrd_packet()
    for seq in range(count):
        bridge.send_system(frame[:4] + bytes([seq]) + frame[5:],
                           _source_server=(3139).to_bytes(4, 'big'))
    port = Port(0, bridge)
    port.socket = QueuedSocket(bridge.transport.packets)
    bridge.dmrd_received = lambda *args: received.append(args[3])
    bridge.transport = None  # Detach the fixture's packet recorder.
    bridge.makeConnection(port)
    return port


class TestOpenBridgeReceive(unittest.TestCase):
    def test_ready_link_served_before_burst_drains(self):
        for version in range(1, 6):
            with self.subTest(version=version):
                heard = []
                busy = receiving_port(version, 47, heard)
                live = receiving_port(version, 1, heard)
                busy.doRead()
                live.doRead()
                self.assertEqual(heard, [0, 1, 2, 3, 0])
                for _ in range(11):
                    busy.doRead()
                self.assertEqual(heard[5:], list(range(4, 47)))
                self.assertFalse(busy.socket.pending)

    def test_preserves_tighter_transport_limit(self):
        bridge = openbridge(3)
        port = Port(0, bridge)
        port.maxThroughput = 100
        bridge.transport = None
        bridge.makeConnection(port)
        self.assertEqual(port.maxThroughput, 100)

    def test_transport_without_read_budget(self):
        bridge = openbridge(3)
        bridge.startProtocol()
        self.assertFalse(hasattr(bridge.transport, 'maxThroughput'))
