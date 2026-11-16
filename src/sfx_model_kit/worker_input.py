import io
import os
import stat


class FrameReader:
    def __init__(self, stream, maximum):
        self.stream = stream
        self.maximum = maximum
        self.buffer = bytearray()
        self.eof = False
        self.eof_reason = None
        self.last_available = None
        self.descriptor = None
        try:
            descriptor = stream.fileno()
            if stat.S_ISFIFO(os.fstat(descriptor).st_mode):
                self.descriptor = descriptor
        except (AttributeError, io.UnsupportedOperation):
            pass
        self.interruptible = self.descriptor is not None
        if self.interruptible and os.name == "nt":
            import ctypes
            from ctypes import wintypes
            import msvcrt

            self.handle = msvcrt.get_osfhandle(self.descriptor)
            self.available = wintypes.DWORD()
            self.peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
            self.peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                 ctypes.POINTER(wintypes.DWORD)]
            self.peek.restype = wintypes.BOOL

    def _available_bytes(self):
        if os.name == "nt":
            import ctypes

            if not self.peek(self.handle, None, 0, None, ctypes.byref(self.available), None):
                error = ctypes.get_last_error()
                if error in (109, 233):
                    self.eof_reason = f'windows_pipe_error_{error}'
                    return None
                raise ctypes.WinError(error)
            return self.available.value
        import select

        readable, _, _ = select.select([self.descriptor], [], [], 0)
        return 65536 if readable else 0

    def readline(self, stopped):
        if not self.interruptible:
            if stopped.is_set():
                return b''
            frame = self.stream.readline(self.maximum)
            if not frame:
                self.eof_reason = 'stream_eof'
            return frame
        while not stopped.is_set():
            boundary = self.buffer.find(b"\n", 0, self.maximum)
            count = boundary + 1 if boundary >= 0 else min(len(self.buffer), self.maximum)
            if boundary >= 0 or len(self.buffer) >= self.maximum or self.eof:
                frame = bytes(self.buffer[:count])
                del self.buffer[:count]
                return frame
            available = self._available_bytes()
            self.last_available = available
            if available is None:
                if self.eof_reason is None:
                    self.eof_reason = 'pipe_disconnected'
                self.eof = True
            elif available:
                chunk = os.read(self.descriptor, min(available, 65536, self.maximum - len(self.buffer)))
                if chunk:
                    self.buffer.extend(chunk)
                else:
                    self.eof_reason = 'empty_read_after_available_bytes'
                    self.eof = True
            else:
                stopped.wait(0.025)
        return b""
