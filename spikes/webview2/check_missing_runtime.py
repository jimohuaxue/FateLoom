"""Run inside a disposable Windows account that has no WebView2 Runtime."""
import ctypes as c
from ctypes import wintypes as win
from pathlib import Path
import subprocess
import sys
import time


def check(exe):
    assert exe.is_file(), f'Missing build: {exe}'
    user = c.WinDLL('user32')
    callback = c.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    user.EnumWindows.argtypes = [callback, win.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, c.POINTER(win.DWORD)]
    user.GetWindowTextW.argtypes = [win.HWND, win.LPWSTR, c.c_int]
    user.IsWindowVisible.argtypes = [win.HWND]
    user.PostMessageW.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPARAM]
    proc = subprocess.Popen([str(exe)])
    found = []

    @callback
    def visit(hwnd, _):
        pid = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        if pid.value == proc.pid and user.IsWindowVisible(hwnd):
            title = c.create_unicode_buffer(160)
            user.GetWindowTextW(hwnd, title, len(title))
            if 'WebView2 Runtime' in title.value:
                found.append(title.value)
                user.PostMessageW(hwnd, 0x10, 0, 0)
        return True

    try:
        for _ in range(100):
            user.EnumWindows(visit, 0)
            if found or proc.poll() is not None:
                break
            time.sleep(0.15)
        assert found, f'Expected missing-runtime notice, exit={proc.poll()}'
        assert proc.wait(timeout=8) == 2
        print('PASS', found[0], 'dismissed, exit 2')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
