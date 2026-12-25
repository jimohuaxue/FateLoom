"""Stage the Electron edition in a fresh directory on Linux or Windows."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from stage_web import stage
from release_assets import desktop_version

ROOT = Path(__file__).resolve().parents[2]
NPM = shutil.which('npm') or 'npm'


def run(*args, cwd=ROOT, env=None):
    subprocess.run(list(map(str,args)), cwd=cwd, env=env, check=True)


def download(url, path, digest, *, fallback=None):
    """Retry transient network errors only. Publish a file after its hash matches."""
    from http.client import IncompleteRead
    from tempfile import NamedTemporaryFile
    import time
    from urllib.error import HTTPError, URLError

    def verify(stream):
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise RuntimeError(f'Checksum mismatch: {path}')

    if path.exists():
        with path.open('rb') as cached:
            verify(cached)
        return

    for attempt in range(4):
        source = fallback if fallback and attempt % 2 else url
        request = urllib.request.Request(source, headers={'Accept': 'application/vnd.github.raw+json'}) if source == fallback else url
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            partial = Path(tmp.name)
        try:
            with urllib.request.urlopen(request, timeout=150) as resp, partial.open('wb') as dst:
                shutil.copyfileobj(resp, dst)
                size = resp.headers.get('Content-Length') if hasattr(resp, 'headers') else None
                if size and dst.tell() != int(size):
                    raise IncompleteRead(b'')
            with partial.open('rb') as stream:
                verify(stream)
            partial.replace(path)
            return
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 3:
                raise
            print(f'Download interrupted for {path.name}, retrying ({attempt + 1}/3)', flush=True)
            time.sleep(2 ** attempt)
        finally:
            partial.unlink(missing_ok=True)


def export_runtime_requirements(lock, edition):
    extra = ['--extra', 'simulation'] if edition == 'full' else []
    run('uv', 'export', '--directory', ROOT / 'backend', '--frozen', '--no-dev',
        '--no-emit-project', *extra, '--output-file', lock, '--quiet')


def runtime_dll_requirement():
    # PyMuPDF needs MSVCP140.dll even on a clean writing-only install. Reuse
    # the same redistributable as the full build, without installing sklearn.
    with (ROOT / 'backend/uv.lock').open('rb') as stream:
        packages = tomllib.load(stream)['package']
    for package in packages:
        if package['name'] == 'scikit-learn':
            for wheel in package['wheels']:
                if wheel['url'].endswith('-cp312-cp312-win_amd64.whl'):
                    return f"scikit-learn=={package['version']} --hash={wheel['hash']}"
    raise RuntimeError('No locked Windows CPython 3.12 wheel for MSVCP140.dll')


def install_windows_packages(lock, target):
    run('uv', 'pip', 'install', '--python-platform', 'x86_64-pc-windows-msvc',
        '--python-version', '3.12', '--no-deps', '--require-hashes',
        '--link-mode', 'copy', '-r', lock, '--target', target)


def build(dest, iscc, edition):
    version = desktop_version()
    dest.mkdir(parents=True,exist_ok=False)
    output=dest/'FateLoom'
    runtime=output/'resources/engine/runtime'
    run(NPM,'ci','--prefix','frontend','--no-fund','--no-audit')
    run(NPM, 'run', 'build', '--prefix', 'frontend', env=dict(os.environ, VITE_FATELOOM_VERSION=version))
    run('uv','python','install','cpython-3.12.16-windows-x86_64-none','--install-dir',dest/'pywin','--no-bin')
    runtime.mkdir(parents=True)
    base=dest/'pywin/cpython-3.12.16-windows-x86_64-none'
    for n in ('Lib','DLLs','tcl'):
        shutil.copytree(base/n,runtime/n,ignore=shutil.ignore_patterns('__pycache__','*.pyc','pip','pip-*.dist-info'))
    for n in ('python.exe','pythonw.exe','vcruntime140.dll','vcruntime140_1.dll','python3.dll','python312.dll','LICENSE.txt'):
        shutil.copyfile(base/n,runtime/n)
    lock=dest/'desktop-lock.txt'
    export_runtime_requirements(lock, edition)
    target=dest/'packages'
    install_windows_packages(lock, target)
    libs=runtime/'Lib/site-packages'
    for f in target.iterdir():
        if f.name in ('bin','Scripts','.lock'):continue
        if f.is_dir():shutil.copytree(f,libs/f.name,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        else:shutil.copyfile(f,libs/f.name)
    dll_source = libs
    if edition == 'writing':
        dll_lock = dest / 'dll-source.txt'
        dll_lock.write_text(runtime_dll_requirement() + '\n', encoding='utf-8')
        dll_source = dest / 'dll-source'
        install_windows_packages(dll_lock, dll_source)
    shutil.copyfile(dll_source / 'sklearn/.libs/msvcp140.dll', runtime / 'msvcp140.dll')
    for module in ('oasis', 'camel', 'torch', 'sentence_transformers', 'transformers'):
        if (libs / module).is_dir() != (edition == 'full'):
            raise RuntimeError(f'Unexpected {module} installation for {edition} edition')
    binary=dest/'electron.zip'
    download('https://github.com/electron/electron/releases/download/v45.8.2/electron-v45.8.2-win32-x64.zip',binary,'995589212d0daceb6e37e828dcc565765c343aba9bf2b7acbc4f912c8b1be3b3')
    with zipfile.ZipFile(binary) as z:
        for n in z.namelist():
            if n.startswith('resources/'):continue
            z.extract(n,output if n!='electron.exe' else dest)
    tools=dest/'tools';tools.mkdir()
    shutil.copyfile(ROOT/'scripts/windows/brand.mjs',tools/'brand.mjs')
    run(NPM,'install','--prefix',tools,'--ignore-scripts','--no-save','--no-fund','--no-audit','resedit@3.1.1','pe-library@2.0.3')
    run('node',tools/'brand.mjs',dest/'electron.exe',ROOT/'frontend/public/favicon.ico',output/'FateLoom.exe',version)
    stage(ROOT,output)
    for folder in [output,output/'resources/engine']:
        (folder/'使用说明.txt').write_text((ROOT/'desktop/使用说明.txt').read_text(encoding='utf-8'),encoding='utf-8-sig',newline='\r\n')
    for f in output.rglob('*'):
        if f.name in ('.env','.git','.netrc','hosts.yml') or f.suffix in ('.log','.pyc'):
            raise RuntimeError(f'Unexpected build input: {f}')
    run(sys.executable,ROOT/'scripts/windows/test_window.py',output/'resources/engine')
    label = 'Writing' if edition == 'writing' else 'Full'
    shutil.make_archive(str(dest / f'FateLoom-{version}-{label}-Windows-x64-Portable'), 'zip', dest, 'FateLoom')
    download(
        'https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_4/Files/Languages/Unofficial/ChineseSimplified.isl',
        dest / 'zh-src.isl',
        '7d544b9bb1d142cfa11f2e5d3cc8abe2e55f8e066c5124e3772675aa236e1278',
        fallback='https://api.github.com/repos/jrsoftware/issrc/contents/Files/Languages/Unofficial/ChineseSimplified.isl?ref=is-6_7_4',
    )
    for src,dst in [(ROOT/'installer/windows/desktop.iss',dest/'setup.iss'),(dest/'zh-src.isl',dest/'zh.isl')]:
        dst.write_text(src.read_text(encoding='utf-8-sig'),encoding='utf-8-sig')
    if iscc:
        run(iscc,'/Q',f'/O{dest}',f'/DDesktopVersion={version}',f'/DStage={output}',f'/DTranslation={dest / "zh.isl"}',dest/'setup.iss')
    print(output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest',type=Path,help='New output directory, preferably with a short path')
    parser.add_argument('--iscc',type=Path,help='Windows: path to ISCC.exe, optional')
    parser.add_argument('--edition', choices=('writing', 'full'), default='writing',
                        help='Include the social simulation runtime only in the full edition')
    args=parser.parse_args()
    build(args.dest.resolve(), args.iscc, args.edition)
