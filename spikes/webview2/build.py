"""Build a separate unsigned WebView2 experiment from a clean Electron Windows stage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED
from verify import verify

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ENGINE = Path('resources/engine')
VERSION = '1.0.4443.33'
SDK = f'microsoft.web.webview2.{VERSION}.nupkg'
DIGEST = 'a570cb0767db31c525040c4f889aa32cedbd71ff92d5fc2e0e98b85f9530d44b'
LIBS = ['Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll']


def sdk(app, cache):
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / SDK
    if file.exists():
        blob = file.read_bytes()
    else:
        with urlopen(f'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{VERSION}/{SDK}', timeout=90) as response:
            blob = response.read()
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        raise ValueError('WebView2 SDK checksum mismatch')
    if not file.exists():
        file.write_bytes(blob)
    with ZipFile(file) as z:
        for lib in LIBS:
            (app / lib).write_bytes(z.read('lib/net462/' + lib))
        (app / 'WebView2Loader.dll').write_bytes(z.read('runtimes/win-x64/native/WebView2Loader.dll'))
        for name in ['LICENSE.txt', 'NOTICE.txt']:
            (app / ('WebView2-' + name)).write_bytes(z.read(name))


def compile_shell(app, mono_root):
    if mono_root:
        mono = mono_root.resolve() / 'usr/bin/mono'
        command = [mono, mono_root.resolve() / 'usr/lib/mono/4.5/mcs.exe', '-sdk:4.8']
        os.environ['MONO_CFG_DIR'] = str(mono_root.resolve() / 'etc')
    elif os.name == 'nt':
        command = [Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe', '-codepage:65001']
    else:
        mono = 'mono'
        command = ['mcs', '-sdk:4.8']
    # Framework csc starts a separate output if -out follows a source file.
    common = command + ['-nologo', '-platform:x64', '-optimize+', '-warnaserror+']
    sources = [HERE / 'WindowProtocol.cs', HERE / 'Engine.cs']
    test = app.parent / 'Checks.exe'
    subprocess.run(common + ['-out:' + str(test), *sources, HERE / 'Checks.cs'], check=True)
    subprocess.run([test] if os.name == 'nt' else [mono, test], check=True)
    subprocess.run(common + ['-target:winexe', '-out:' + str(app / 'FateLoom.exe'),
                   '-win32icon:' + str(ROOT / 'frontend/public/favicon.ico'),
                   '-r:System.Windows.Forms.dll', '-r:System.Drawing.dll',
                   *['-r:' + str(app / lib) for lib in LIBS], *sources, HERE / 'Shell.cs'], check=True)
    (app / 'FateLoom.exe.config').write_text(
        '<configuration><startup><supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.8"/></startup></configuration>\n', encoding='utf-8')


def validate(root):
    for item in root.rglob('*'):
        if (item.is_symlink() or item.name in {'.git', '.netrc', 'hosts.yml', '__pycache__'}
                or item.name.startswith('.env') or item.suffix in {'.log', '.pyc', '.key', '.pfx'}):
            raise ValueError(f'Unexpected input: {item}')


def copy_engine(source, app, refresh):
    if not refresh:
        shutil.copytree(source / ENGINE, app / ENGINE)
    else:
        # Stage into a clean directory so deleted modules or old assets cannot survive a refresh.
        sys.path.insert(0, str(ROOT / 'scripts/windows'))
        from stage_web import stage
        with TemporaryDirectory(dir=app.parent) as temp:
            stage(ROOT, Path(temp))
            shutil.copytree(Path(temp) / ENGINE, app / ENGINE)
        shutil.copytree(source / ENGINE / 'runtime', app / ENGINE / 'runtime')
    for name in ['LICENSE.txt', 'NOTICE.txt']:
        shutil.copyfile(source / name, app / name)
    (app / '使用说明.txt').write_text((HERE / '使用说明.txt').read_text(encoding='utf-8-sig'),
                                  encoding='utf-8-sig', newline='\r\n')
    shutil.copyfile(ROOT / 'docs/BACKUP.md', app / 'BACKUP.md')
    validate(app)


def archive(out, label, shell, app):
    paths = sorted((p.relative_to(shell), p) for p in shell.rglob('*')
                   if p.is_file() and not p.is_relative_to(shell / ENGINE))
    result = {}
    if label == 'Electron':
        # Refresh the documentation shipped alongside a cached Electron shell.
        docs = {Path('使用说明.txt'): ROOT / 'desktop/使用说明.txt', Path('BACKUP.md'): ROOT / 'docs/BACKUP.md'}
        paths = [(rel, src) for rel, src in paths if rel not in docs] + list(docs.items())
    for part, suffix in [('shell', '-shell'), ('package', '')]:
        if part == 'package':
            paths.extend(sorted((p.relative_to(app), p) for p in (app / ENGINE).rglob('*') if p.is_file()))
        target = out / f'FateLoom-{label}-win-x64{suffix}.zip'
        with ZipFile(target, 'w', compression=ZIP_DEFLATED, compresslevel=6) as z:
            for relative, path in paths:
                z.write(path, 'FateLoom/' + relative.as_posix())
        result[part] = {'raw_bytes': sum(p.stat().st_size for _, p in paths), 'zip_bytes': target.stat().st_size,
                        'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Electron FateLoom directory, read only')
    parser.add_argument('out', type=Path, help='New output directory outside the source')
    parser.add_argument('--cache', type=Path, help='Directory for the pinned NuGet package')
    parser.add_argument('--mono-root', type=Path, help='Locally extracted Arch Mono package root')
    parser.add_argument('--refresh', action='store_true', help='Restage backend, locales and built frontend/dist from checkout')
    parser.add_argument('--compare', action='store_true', help='Also ZIP Electron with the identical engine')
    args = parser.parse_args()
    source, out = args.source.resolve(), args.out.resolve()
    if out.is_relative_to(source) or (args.cache and args.cache.resolve().is_relative_to(source)):
        parser.error('Keep all build outputs outside the source')
    for name in ['runtime/python.exe', 'backend/window_server.py', 'frontend/dist/index.html']:
        if not (source / ENGINE / name).is_file():
            parser.error('Incomplete source engine: ' + name)
    validate(source)
    app = out / 'FateLoom'
    out.mkdir(parents=True)
    app.mkdir()
    sdk(app, args.cache or out / 'cache')
    compile_shell(app, args.mono_root)
    copy_engine(source, app, args.refresh)
    stats = {'WebView2': archive(out, 'WebView2', app, app)}
    verify(source, out, args.refresh)
    if args.compare:
        stats['Electron'] = archive(out, 'Electron', source, app)
    (out / 'sizes.json').write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(stats, indent=2))


if __name__ == '__main__':
    main()
