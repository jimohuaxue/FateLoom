"""Validate the tag and collect only the two tested Electron builds for Releases."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def desktop_version():
    version = json.loads((ROOT / 'desktop/package.json').read_text(encoding='utf-8'))['version']
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}', version):
        raise ValueError('Expected a three-part desktop version')
    if max(map(int, version.split('.'))) > 65535:
        raise ValueError('Version exceeds the Windows version resource range')
    return version


def version_for_tag(tag):
    version = desktop_version()
    if tag != 'v' + version:
        raise ValueError(f'Tag must match desktop/package.json: v{version}')
    return version


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_paths(paths, *, source=False):
    """Run on staging, and again on both archives before publication."""
    probes = {'workspace_check.js', 'interruption_fixture.py', 'interruption_check.js',
              'check_credentials.py', 'check_simulation.py', 'test_upgrade.py', 'test_workspace.py'}
    for path in paths:
        parts = path.replace('\\', '/').lower().rstrip('/').split('/')
        name = parts[-1]
        if source and parts[1:] in (['.env.example'], ['.env.docker.example']):
            continue
        # openai/resources/uploads is an SDK module in both Windows runtimes.
        profile = ('uploads' in parts or 'logs' in parts) and 'site-packages' not in parts
        if ((not source and name in probes) or name in {'.netrc', 'hosts.yml', 'llm_api_key', 'llm_boost_api_key'}
                or name.startswith(('.env', 'fateloom.sqlite3', '.library-v1.sqlite3'))
                or name.endswith(('.log', '.pyc')) or '.log.' in name
                or profile or '.git' in parts):
            raise ValueError('Test data or private files in download')


def collect(tag, sha, base, dest):
    version = version_for_tag(tag)
    source = f'FateLoom-{version}-Source.zip'
    assets = {}
    for label in ('Writing', 'Full'):
        folder = base / f'FateLoom-{label.lower()}-Windows-x64'
        prefix = f'FateLoom-{version}-{label}-Windows-x64'
        setup, portable = prefix + '-Setup.exe', prefix + '-Portable.zip'
        expected = {setup, portable, source}
        if not folder.is_dir() or folder.is_symlink() or {p.name for p in folder.iterdir()} != expected | {'SHA256SUMS.txt'}:
            raise ValueError(f'Incomplete or unexpected {label} downloads')
        if any(p.is_symlink() or not p.is_file() for p in folder.iterdir()):
            raise ValueError('Expected only regular files')
        lines = (folder / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()
        if sorted(lines) != sorted(f'{digest(folder / name)}  {name}' for name in expected):
            raise ValueError(f'Invalid {label} checksums')
        with (folder / setup).open('rb') as installer:
            if installer.read(2) != b'MZ':
                raise ValueError('Missing Windows installer')
        with ZipFile(folder / portable) as package:
            paths = set(package.namelist())
            required = {'FateLoom/FateLoom.exe', 'FateLoom/resources/app/main.cjs',
                        'FateLoom/resources/engine/runtime/python.exe', 'FateLoom/resources/app/package.json'}
            if not required <= paths or package.testzip() is not None:
                raise ValueError('Incomplete Electron package')
            if json.loads(package.read('FateLoom/resources/app/package.json'))['version'] != version:
                raise ValueError('Packaged application version mismatch')
            if ('FateLoom/resources/engine/runtime/Lib/site-packages/oasis/__init__.py' in paths) != (label == 'Full'):
                raise ValueError('Wrong edition')
            check_paths(paths)
        with ZipFile(folder / source) as archive:
            check_paths(archive.namelist(), source=True)
            if archive.comment != sha.encode('ascii') or 'FateLoom/LICENSE' not in archive.namelist() or archive.testzip():
                raise ValueError('Unexpected source revision')
        # Git archive compression and timestamps can differ between Windows runners.
        # The embedded commit identifies each archive, not a machine-specific ZIP hash.
        assets.setdefault(source, folder / source)
        for name in (setup, portable):
            assets[name.replace(f'-{version}-', '-', 1)] = folder / name
    dest.mkdir(exist_ok=False)
    checks = []
    for name, original in sorted(assets.items()):
        shutil.copyfile(original, dest / name)
        checksum = digest(dest / name)
        if checksum != digest(original):
            raise ValueError(f'Copy verification failed for {name}')
        checks.append(f'{checksum}  {name}\n')
    (dest / 'SHA256SUMS.txt').write_text(''.join(checks), encoding='ascii')


if __name__ == '__main__':
    if len(sys.argv) == 2:
        print(version_for_tag(sys.argv[1]))
    else:
        tag, sha, base, dest = sys.argv[1:]
        collect(tag, sha, Path(base), Path(dest))
