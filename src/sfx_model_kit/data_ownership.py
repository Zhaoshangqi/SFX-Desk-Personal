import ctypes
from .local_data_path import local_data_path
import json
import os
from contextlib import contextmanager
from pathlib import Path


DESKTOP_LEASE = ".desktop-owner.lock"
WORKER_LEASE = ".worker-owner.lock"


class DataRootInUse(RuntimeError):
    pass


def open_lease(path, reset=False):
    if os.name != "nt":
        raise OSError("Desktop process ownership currently requires Windows")
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    handle = create_file(str(path), 0xC0000000, 1, None, 2 if reset else 4, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        if code in (32, 33):
            raise DataRootInUse(f"Data root is already in use: {path.parent}")
        raise ctypes.WinError(code)
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        close_handle = kernel.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL
        close_handle(handle)
        raise
    try:
        os.set_inheritable(descriptor, False)
        return os.fdopen(descriptor, "r+b", buffering=0)
    except BaseException:
        os.close(descriptor)
        raise


@contextmanager
def live_processes(chain):
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel.OpenProcess
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_process.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    process_times = kernel.GetProcessTimes
    process_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    process_times.restype = wintypes.BOOL
    wait = kernel.WaitForSingleObject
    wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    wait.restype = wintypes.DWORD
    handles = []
    births = []
    try:
        for process_id in chain:
            handle = open_process(0x101000, False, process_id)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
            creation, exited, system, user = [wintypes.FILETIME() for unused in range(4)]
            if not process_times(handle, ctypes.byref(creation), ctypes.byref(exited), ctypes.byref(system), ctypes.byref(user)):
                raise ctypes.WinError(ctypes.get_last_error())
            births.append((creation.dwHighDateTime << 32) | creation.dwLowDateTime)
        if any(wait(handle, 0) != 258 for handle in handles):
            raise OSError("Desktop ancestor has exited or cannot be verified")
        yield births
    finally:
        for handle in reversed(handles):
            close_handle(handle)


def has_live_ancestor(owner_pid):
    from ctypes import wintypes
    if type(owner_pid) is not int or owner_pid <= 0:
        return False

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                    ("executable", wintypes.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    first = kernel.Process32FirstW
    next_entry = kernel.Process32NextW
    for operation in (first, next_entry):
        operation.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        operation.restype = wintypes.BOOL
    handle = snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        if not first(handle, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        parents = {}
        while True:
            parents[entry.pid] = entry.parent
            if not next_entry(handle, ctypes.byref(entry)):
                code = ctypes.get_last_error()
                if code != 18:
                    raise ctypes.WinError(code)
                break
    finally:
        close_handle(handle)
    current = os.getpid()
    seen = {current}
    chain = [current]
    for unused in range(8):
        current = parents.get(current)
        if current not in parents or current in seen:
            return False
        chain.append(current)
        if current == owner_pid:
            try:
                with live_processes(chain) as births:
                    return all(parent <= child for child, parent in zip(births, births[1:]))
            except OSError:
                return False
        seen.add(current)
    return False


class WorkerOwnership:
    def __init__(self, root, desktop_session=None):
        self.desktop = None
        self.worker = None
        root = Path(root).resolve()
        if not local_data_path(root):
            raise ValueError("Personal data requires an absolute local directory")
        root.mkdir(parents=True, exist_ok=True)
        try:
            if desktop_session is None:
                self.desktop = open_lease(root / DESKTOP_LEASE, reset=True)
            self.worker = open_lease(root / WORKER_LEASE)
            if desktop_session is not None:
                try:
                    probe = open_lease(root / DESKTOP_LEASE)
                except DataRootInUse:
                    pass
                else:
                    probe.close()
                    raise DataRootInUse("Desktop session is not active")
                with (root / DESKTOP_LEASE).open("rb") as metadata:
                    payload = metadata.read(1025)
                if len(payload) > 1024:
                    raise DataRootInUse("Desktop ownership metadata is invalid")
                try:
                    owner = json.loads(payload)
                except (ValueError, UnicodeError) as error:
                    raise DataRootInUse("Desktop ownership metadata is invalid") from error
                if (not isinstance(owner, dict) or type(owner.get("version")) is not int or owner["version"] != 1
                        or owner.get("session") != desktop_session or not has_live_ancestor(owner.get("pid"))):
                    raise DataRootInUse("Desktop session does not belong to this worker's parent")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.worker is not None:
            self.worker.close()
            self.worker = None
        if self.desktop is not None:
            self.desktop.close()
            self.desktop = None
