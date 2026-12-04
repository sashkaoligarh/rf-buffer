import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import threading

from rfbuffer.transport import NativeTransport


# Disposable child protocol emulator. No Windows/game APIs or native module.
SERVER = """
import sys, time
mode = sys.argv[1]
if mode == 'slow': time.sleep(.3)
if mode == 'no_hello': time.sleep(60)
print('BAD' if mode == 'bad_hello' else 'READY RFBufferAction 6', flush=True)
for line in sys.stdin:
    window, cookie = map(int, line.split())
    if mode == 'timeout': time.sleep(60)
    print('RESULT', cookie + (mode == 'wrong_cookie'), 0, flush=True)
"""


class TransportTests(unittest.TestCase):
    def bridge(self, mode='normal'):
        bridge = NativeTransport([sys.executable, '-u', '-c', SERVER, mode])
        self.addCleanup(bridge.close, force=True)
        return bridge

    def wait_ready(self, bridge):
        deadline = time.monotonic() + 10
        while not bridge.ready and not bridge.error and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(bridge.ready, bridge.error)

    def test_slow_start_is_async_and_multiple_commands_reuse_one_process(self):
        bridge = self.bridge('slow')
        bridge.start()
        self.assertFalse(bridge.ready)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 1)
        self.wait_ready(bridge)
        process = bridge.process
        self.assertEqual(bridge.invoke(100, 2), 0)
        self.assertEqual(bridge.invoke(200, 3), 0)
        self.assertIs(bridge.process, process)
        bridge.close()
        self.assertEqual(process.poll(), 0)
        self.assertFalse(bridge.ready)

    def test_response_cookie_mismatch_stops_transport_without_replay(self):
        bridge = self.bridge('wrong_cookie')
        bridge.start()
        self.wait_ready(bridge)
        with self.assertRaisesRegex(RuntimeError, 'identity mismatch'):
            bridge.invoke(100, 4)
        self.assertFalse(bridge.ready)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 5)

    def test_response_timeout_kills_our_child_and_cannot_be_reused(self):
        bridge = self.bridge('timeout')
        bridge.start()
        self.wait_ready(bridge)
        with self.assertRaises(subprocess.TimeoutExpired):
            bridge.invoke(100, 6, timeout=.1)
        self.assertIsNotNone(bridge.process.poll())
        self.assertFalse(bridge.ready)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 7)

    def test_close_during_startup_never_sends_a_late_command(self):
        bridge = self.bridge('slow')
        bridge.start()
        bridge.close()
        self.assertFalse(bridge.ready)
        self.assertIsNotNone(bridge.process.poll())
        bridge.start()
        self.assertFalse(bridge.ready)

    def test_close_terminates_child_stalled_before_handshake(self):
        bridge = self.bridge('no_hello')
        bridge.start()
        until = time.monotonic() + 10
        while bridge.process is None and time.monotonic() < until:
            time.sleep(.01)
        self.assertIsNotNone(bridge.process)
        bridge.close()
        self.assertIsNotNone(bridge.process.poll())
        self.assertFalse(bridge._thread.is_alive())
        self.assertFalse(bridge.ready)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 11)

    def test_startup_timeout_stops_child_without_sending_commands(self):
        bridge = self.bridge('no_hello')
        bridge.start()
        until = time.monotonic() + 10
        while bridge.process is None and time.monotonic() < until:
            time.sleep(.01)
        self.assertIsNotNone(bridge.process)
        # Windows may report the same monotonic tick as start(); explicitly
        # place startup in the past instead of relying on a positive delta.
        bridge._started -= bridge.STARTUP_TIMEOUT + 1
        bridge.poll()
        self.assertIn('startup timed out', bridge.error)
        self.assertIsNotNone(bridge.process.poll())
        self.assertFalse(bridge.ready)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 12)

    def test_close_during_blocked_process_creation_cleans_up_late_child(self):
        entered, release = threading.Event(), threading.Event()
        original = subprocess.Popen
        bridge = self.bridge()
        def slow_creation(*args, **kwargs):
            entered.set()
            release.wait(timeout=10)
            return original(*args, **kwargs)
        with patch('rfbuffer.transport.subprocess.Popen', side_effect=slow_creation):
            try:
                bridge.start()
                self.assertTrue(entered.wait(timeout=2))
                bridge.close(force=True)
                self.assertIsNone(bridge.process)
                with self.assertRaises(RuntimeError):
                    bridge.invoke(100, 10)
            finally:
                release.set()
                bridge._thread.join(timeout=10)
        self.assertFalse(bridge._thread.is_alive())
        self.assertIsNotNone(bridge.process.poll())
        self.assertFalse(bridge.ready)

    def test_old_loader_protocol_is_rejected_before_commands(self):
        bridge = self.bridge('bad_hello')
        bridge.start()
        until = time.monotonic() + 10
        while not bridge.error and time.monotonic() < until:
            time.sleep(.01)
        self.assertIn('protocol mismatch', bridge.error)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 8)

    def test_idle_loader_death_is_not_automatically_restarted(self):
        bridge = self.bridge()
        bridge.start()
        self.wait_ready(bridge)
        process = bridge.process
        process.terminate()
        process.wait(timeout=5)
        bridge.poll()
        self.assertFalse(bridge.ready)
        self.assertTrue(bridge.error)
        bridge.start()
        self.assertIs(bridge.process, process)
        with self.assertRaises(RuntimeError):
            bridge.invoke(100, 9)

