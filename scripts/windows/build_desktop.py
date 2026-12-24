"""Stage the Electron edition in a fresh directory on Linux or Windows."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from stage_web import stage

ROOT = Path(__file__).resolve().parents[2]
NPM = shutil.which('npm') or 'npm'


def run(*args, cwd=ROOT):
    subprocess.run(list(map(str,args)),cwd=cwd,check=True)


def download(url, path, digest):
    if not path.exists():
        with urllib.request.urlopen(url,timeout=150) as resp, path.open('xb') as dst:
            shutil.copyfileobj(resp,dst)
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=digest:
            raise RuntimeError(f'Checksum mismatch: {path}')


def build(dest, iscc):
    dest.mkdir(parents=True,exist_ok=False)
    output=dest/'FateLoom'
    runtime=output/'resources/engine/runtime'
    run(NPM,'ci','--prefix','frontend','--no-fund','--no-audit')
    run(NPM,'run','build','--prefix','frontend')
    run('uv','python','install','cpython-3.12.16-windows-x86_64-none','--install-dir',dest/'pywin','--no-bin')
    runtime.mkdir(parents=True)
    base=dest/'pywin/cpython-3.12.16-windows-x86_64-none'
    for n in ('Lib','DLLs','tcl'):
        shutil.copytree(base/n,runtime/n,ignore=shutil.ignore_patterns('__pycache__','*.pyc','pip','pip-*.dist-info'))
    for n in ('python.exe','pythonw.exe','vcruntime140.dll','vcruntime140_1.dll','python3.dll','python312.dll','LICENSE.txt'):
        shutil.copyfile(base/n,runtime/n)
    lock=dest/'desktop-lock.txt'
    run('uv','export','--directory',ROOT/'backend','--frozen','--no-dev','--no-emit-project','--output-file',lock,'--quiet')
    target=dest/'packages'
    run('uv','pip','install','--python-platform','x86_64-pc-windows-msvc','--python-version','3.12','--no-deps','--require-hashes','--link-mode','copy','-r',lock,'--target',target)
    libs=runtime/'Lib/site-packages'
    for f in target.iterdir():
        if f.name in ('bin','Scripts','.lock'):continue
        if f.is_dir():shutil.copytree(f,libs/f.name,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        else:shutil.copyfile(f,libs/f.name)
    shutil.copyfile(libs/'sklearn/.libs/msvcp140.dll',runtime/'msvcp140.dll')
    binary=dest/'electron.zip'
    download('https://github.com/electron/electron/releases/download/v45.8.2/electron-v45.8.2-win32-x64.zip',binary,'995589212d0daceb6e37e828dcc565765c343aba9bf2b7acbc4f912c8b1be3b3')
    with zipfile.ZipFile(binary) as z:
        for n in z.namelist():
            if n.startswith('resources/'):continue
            z.extract(n,output if n!='electron.exe' else dest)
    tools=dest/'tools';tools.mkdir()
    shutil.copyfile(ROOT/'scripts/windows/brand.mjs',tools/'brand.mjs')
    run(NPM,'install','--prefix',tools,'--ignore-scripts','--no-save','--no-fund','--no-audit','resedit@3.1.1','pe-library@2.0.3')
    run('node',tools/'brand.mjs',dest/'electron.exe',ROOT/'frontend/public/favicon.ico',output/'FateLoom.exe')
    stage(ROOT,output)
    for folder in [output,output/'resources/engine']:
        (folder/'使用说明.txt').write_text((ROOT/'desktop/使用说明.txt').read_text(encoding='utf-8'),encoding='utf-8-sig',newline='\r\n')
    for f in output.rglob('*'):
        if f.name in ('.env','.git','.netrc','hosts.yml') or f.suffix in ('.log','.pyc'):
            raise RuntimeError(f'Unexpected build input: {f}')
    run(sys.executable,ROOT/'scripts/windows/test_window.py',output/'resources/engine')
    shutil.make_archive(str(dest/'FateLoom-0.1.0-Windows-x64-Portable'),'zip',dest,'FateLoom')
    download('https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_4/Files/Languages/Unofficial/ChineseSimplified.isl',dest/'zh-src.isl','7d544b9bb1d142cfa11f2e5d3cc8abe2e55f8e066c5124e3772675aa236e1278')
    for src,dst in [(ROOT/'installer/windows/desktop.iss',dest/'setup.iss'),(dest/'zh-src.isl',dest/'zh.isl')]:
        dst.write_text(src.read_text(encoding='utf-8-sig'),encoding='utf-8-sig')
    if iscc:
        run(iscc,'/Q',f'/O{dest}',f'/DStage={output}',f'/DTranslation={dest / "zh.isl"}',dest/'setup.iss')
    print(output)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest',type=Path,help='New output directory, preferably with a short path')
    parser.add_argument('--iscc',type=Path,help='Windows: path to ISCC.exe, optional')
    args=parser.parse_args()
    build(args.dest.resolve(), args.iscc)
