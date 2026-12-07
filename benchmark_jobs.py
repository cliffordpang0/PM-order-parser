"""Shared status for sequential local development benchmarks."""
import json
import os
from pathlib import Path
from parser import ROOT, load_json

LOCK = ROOT / '.benchmark-lock.json'
PROGRESS = ROOT / 'benchmark-progress.json'

def benchmark_running():
    try:
        pid = load_json(LOCK)['pid']
        if not isinstance(pid, int) or pid <= 0:
            return False
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
            kernel.GetExitCodeProcess.restype = wintypes.BOOL
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
            finally:
                kernel.CloseHandle(handle)
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False

def benchmark_progress():
    if not PROGRESS.exists():
        return None
    data = load_json(PROGRESS)
    try:
        hk_suite = load_json(LOCK).get('kind') in ('hk_security_master', 'hk_wire_v2')
    except (OSError, ValueError):
        hk_suite = False
    data['active'] = benchmark_running() and not hk_suite
    for run in data.get('runs', []):
        name = run.get('name', '')
        if not name or Path(name).name != name:
            continue
        responses = ROOT / 'runs' / name / 'responses.json'
        run['saved'] = len(load_json(responses)) if responses.exists() else 0
    return data
