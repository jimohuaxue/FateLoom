"""Verify the shipped engine against the staged Electron tree, including the ZIP."""
from pathlib import Path
from zipfile import ZipFile
import struct
import sys


def files(root):
    return {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}


def verify(electron, output, refresh=False):
    app = output / 'FateLoom'
    exe = app / 'FateLoom.exe'
    assert exe.is_file(), f'Missing build: {exe}'
    pe = exe.read_bytes()
    offset = struct.unpack_from('<I', pe, 60)[0]
    assert pe[offset:offset+6] == b'PE\0\0\x64\x86', 'not AMD64'
    assert struct.unpack_from('<H', pe, offset + 24 + 68)[0] == 2, 'not a GUI executable'
    assert struct.unpack_from('<II', pe, offset + 24 + 112 + 32) == (0, 0), 'expected unsigned'
    assert not (app / 'resources/app').exists()
    for dll in ('Microsoft.Web.WebView2.Core', 'Microsoft.Web.WebView2.WinForms', 'WebView2Loader'):
        assert (app / (dll + '.dll')).is_file(), dll
    engine = Path('resources/engine/runtime' if refresh else 'resources/engine')
    assert files(electron / engine) == files(app / engine)
    with ZipFile(output / 'FateLoom-WebView2-win-x64.zip') as z:
        assert set(z.namelist()) == {'FateLoom/' + p for p in files(app)}
        for name in z.namelist():
            entry = Path(name).relative_to('FateLoom')
            data = z.read(name)
            assert data == (app / entry).read_bytes(), name
            if entry.is_relative_to(engine):
                assert data == (electron / entry).read_bytes(), name
    print('PASS unsigned x64 GUI, WebView2 libraries, ZIP and identical', engine, len(files(app / engine)))


if __name__ == '__main__':
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
