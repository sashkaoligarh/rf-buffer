"""A private, persistent loader pipe. Startup never runs a game command."""

from dataclasses import dataclass, field
import queue
import subprocess
import sys
import threading
import time


@dataclass
class _Command:
    window: int
    cookie: int
    done: threading.Event = field(default_factory=threading.Event)
    result: int | None = None
    error: str | None = None


class NativeTransport:
    STARTUP_TIMEOUT = 30

    def __init__(self, command):
        self.command = list(command)
        self.process = None
        self.error = None
        self.start_seconds = None
        self._started = None
        self._thread = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._commands = queue.Queue(maxsize=1)
        self._invoking = threading.Lock()

    def start(self):
        if self._thread is None and not self._stop.is_set():
            self._started = time.monotonic()
            self._thread = threading.Thread(target=self._run, name="RFBuffer loader", daemon=True)
            self._thread.start()

    def poll(self):
        if (self._started is not None and not self._ready.is_set()
                and not self._stop.is_set() and not self.error
                and time.monotonic() - self._started > self.STARTUP_TIMEOUT):
            self.error = "Native loader startup timed out"
            self.close(force=True)
        if self._ready.is_set() and self.process.poll() is not None and not self._stop.is_set():
            self.error = "Native loader exited"
            self._ready.clear()

    @property
    def ready(self):
        self.poll()
        return self._ready.is_set() and not self.error and not self._stop.is_set()

    def invoke(self, window, cookie, timeout=8):
        if not self.ready:
            raise RuntimeError(self.error or "Native loader is not ready")
        if not self._invoking.acquire(blocking=False):
            raise RuntimeError("Concurrent native commands are not allowed")
        try:
            command = _Command(window, cookie)
            self._commands.put_nowait(command)
            if not command.done.wait(timeout):
                self.error = "Native loader response timed out"
                self.close(force=True)
                raise subprocess.TimeoutExpired(self.command, timeout)
            if command.error:
                raise RuntimeError(command.error)
            return command.result
        finally:
            self._invoking.release()

    def close(self, *, force=False):
        self._stop.set()
        self._ready.clear()
        if force and self.process is not None:
            try:
                self.process.kill()
            except OSError:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=3 if not force else 1)
            # A child can stall before its handshake or while replying. Closing
            # the worker must also end that child, even on the graceful path.
            if self._thread.is_alive() and self.process is not None:
                try:
                    self.process.kill()
                except OSError:
                    pass
                self._thread.join(timeout=1)

    def _run(self):
        command = None
        try:
            started = time.perf_counter()
            self.process = subprocess.Popen(
                self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            self.start_seconds = time.perf_counter() - started
            # Closing during slow CreateProcess must never send a late command.
            if self._stop.is_set():
                return
            if self.process.stdout.readline().strip() != b"READY RFBufferAction 6":
                raise RuntimeError("Native loader protocol mismatch")
            self._ready.set()
            while not self._stop.is_set():
                try:
                    command = self._commands.get(timeout=.1)
                except queue.Empty:
                    if self.process.poll() is not None:
                        raise RuntimeError("Native loader exited")
                    continue
                if self._stop.is_set():
                    break
                self.process.stdin.write(f"{command.window} {command.cookie}\n".encode("ascii"))
                self.process.stdin.flush()
                reply = self.process.stdout.readline().strip().split()
                if len(reply) != 3 or reply[0] != b"RESULT" or int(reply[1]) != command.cookie:
                    raise RuntimeError("Native loader response identity mismatch")
                command.result = int(reply[2])
                command.done.set()
                command = None
        except Exception as error:
            self.error = self.error or str(error)
        finally:
            self._ready.clear()
            if command is not None:
                command.error = self.error or "Native loader stopped before completion"
                command.done.set()
            if self.process is not None:
                for pipe in (self.process.stdin, self.process.stdout):
                    if pipe:
                        try:
                            pipe.close()
                        except OSError:
                            pass
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
