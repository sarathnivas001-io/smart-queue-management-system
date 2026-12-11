"""Small process/host resource sampler using standard Windows and POSIX APIs."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time

from app.observability.metrics import (
    HOST_AVAILABLE_MEMORY,
    PROCESS_CPU_CORES,
    PROCESS_CPU_SECONDS,
    PROCESS_RSS,
    PROCESS_UPTIME,
)

_PROCESS_STARTED = time.monotonic()


def _windows_memory() -> tuple[int | None, int | None]:
    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    process_rss = None
    host_available = None
    try:
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ProcessMemoryCounters),
            ctypes.c_ulong,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        process = kernel32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
            process_rss = int(counters.WorkingSetSize)
    except (AttributeError, OSError):
        pass
    try:
        state = MemoryStatus()
        state.dwLength = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            host_available = int(state.ullAvailPhys)
    except (AttributeError, OSError):
        pass
    return process_rss, host_available


def _posix_memory() -> tuple[int | None, int | None]:
    process_rss = None
    host_available = None
    try:
        with open("/proc/self/statm", encoding="ascii") as statm:
            resident_pages = int(statm.read().split()[1])
        process_rss = resident_pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    host_available = int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    return process_rss, host_available


class ResourceSampler:
    def __init__(self, interval_seconds: float):
        self.interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_wall = time.monotonic()
        self._last_cpu = time.process_time()

    def sample_once(self) -> None:
        now = time.monotonic()
        cpu_now = time.process_time()
        elapsed = max(now - self._last_wall, 1e-6)
        cpu_delta = max(cpu_now - self._last_cpu, 0.0)
        if cpu_delta:
            PROCESS_CPU_SECONDS.inc(cpu_delta)
        PROCESS_CPU_CORES.set(cpu_delta / elapsed)
        PROCESS_UPTIME.set(now - _PROCESS_STARTED)
        self._last_wall, self._last_cpu = now, cpu_now
        process_rss, host_available = _windows_memory() if sys.platform == "win32" else _posix_memory()
        if process_rss is not None:
            PROCESS_RSS.set(process_rss)
        if host_available is not None:
            HOST_AVAILABLE_MEMORY.set(host_available)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.sample_once()

        def run() -> None:
            while not self._stop.wait(self.interval_seconds):
                self.sample_once()

        self._thread = threading.Thread(target=run, name="sqms-resource-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=max(1.0, self.interval_seconds + 0.5))


_sampler: ResourceSampler | None = None


def start_resource_sampler(interval_seconds: float) -> ResourceSampler:
    global _sampler
    if _sampler is None:
        _sampler = ResourceSampler(interval_seconds)
    _sampler.start()
    return _sampler


def stop_resource_sampler() -> None:
    if _sampler is not None:
        _sampler.stop()
