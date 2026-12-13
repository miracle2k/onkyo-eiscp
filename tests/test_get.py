"""Tests for eISCP.get() reading the TCP stream, over a local socket pair
that stands in for the receiver.
"""

import socket
import struct

import pytest

from eiscp.core import eISCP


def packet(message):
    """An eISCP packet as the receiver sends it."""
    body = ('!1' + message + '\x1a\r\n').encode()
    return struct.pack('! 4s I I b 3s', b'ISCP', 16, len(body), 1,
                       b'\x00\x00\x00') + body


class TestGet:
    def setup_method(self, method):
        ours, self.remote = socket.socketpair()
        ours.setblocking(0)
        self.receiver = eISCP('unused')
        self.receiver.command_socket = ours  # already "connected"

    def teardown_method(self, method):
        self.receiver.disconnect()
        self.remote.close()

    def test_whole_messages(self):
        self.remote.sendall(packet('LMD80') + packet('IFAHDMI 4,PCM'))
        assert self.receiver.get(0.1) == 'LMD80'
        assert self.receiver.get(0.1) == 'IFAHDMI 4,PCM'
        assert self.receiver.get(0) is None

    def test_header_split_across_reads(self):
        # Used to fail with "assert len(bytes) == 16" (#140).
        data = packet('LMD80')
        self.remote.sendall(data[:10])
        assert self.receiver.get(0.05) is None
        self.remote.sendall(data[10:])
        assert self.receiver.get(0.1) == 'LMD80'

    def test_body_split_across_reads_is_not_lost(self):
        # Used to drop the partial body, leaving the stream out of step (#109).
        data = packet('LMD01')
        self.remote.sendall(data[:20])
        assert self.receiver.get(0) is None
        self.remote.sendall(data[20:] + packet('IFAHDMI 4,PCM'))
        assert self.receiver.get(0.1) == 'LMD01'
        assert self.receiver.get(0.1) == 'IFAHDMI 4,PCM'

    def test_one_byte_at_a_time(self):
        data = packet('MVL56') + packet('AMT00')
        received = []
        for i in range(len(data)):
            self.remote.sendall(data[i:i + 1])
            message = self.receiver.get(0.01)
            if message:
                received.append(message)
        assert received == ['MVL56', 'AMT00']

    def test_skips_to_next_header_when_out_of_step(self):
        self.remote.sendall(b'junk' * 5 + packet('PWR01'))
        assert self.receiver.get(0.1) == 'PWR01'

    def test_closed_connection_raises_socket_error(self):
        self.remote.close()
        with pytest.raises(socket.error):
            self.receiver.get(0.1)
        assert self.receiver.command_socket is None

    def test_raw_during_a_burst_of_updates(self):
        # raw() first drains pending messages with get(False); a message
        # still arriving at that point must not be lost or break the reply.
        burst = packet('IFAHDMI 4,PCM')
        self.remote.sendall(burst[:25])
        self.receiver.send = lambda message: self.remote.sendall(
            burst[25:] + packet('IFV,,') + packet('LMD80'))
        assert self.receiver.raw('LMD80') == 'LMD80'
