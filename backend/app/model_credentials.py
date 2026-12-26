"""Storage for the two model keys. Never include a value or path in public status."""
import ctypes as ct
from ctypes import wintypes as win
from functools import cached_property
import hashlib
from io import StringIO
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from dotenv import set_key
from dotenv.parser import parse_stream


KEYS = ('LLM_API_KEY', 'LLM_BOOST_API_KEY')
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2  # Current user, persists across logons on this PC.
ERROR_NOT_FOUND = 1168
MAX_BLOB = 2560
VAULT_ERROR = '无法读写或验证 Windows 凭据。请检查凭据管理器并重启，未将新密钥写入 .env。'
LEGACY_CHANGED = '旧配置与当前密钥不一致或无法安全识别，已保留 .env。请检查后重启。'


class CredentialError(Exception):
    """Only fixed, user-safe messages may cross the API boundary."""


class _Credential(ct.Structure):
    # wincred.h CREDENTIALW. The blob is counted in bytes, never NUL-terminated.
    _fields_ = [
        ('Flags', win.DWORD), ('Type', win.DWORD), ('TargetName', win.LPWSTR),
        ('Comment', win.LPWSTR), ('LastWritten', win.FILETIME),
        ('CredentialBlobSize', win.DWORD), ('CredentialBlob', ct.c_void_p),
        ('Persist', win.DWORD), ('AttributeCount', win.DWORD),
        ('Attributes', ct.c_void_p), ('TargetAlias', win.LPWSTR), ('UserName', win.LPWSTR),
    ]


class WindowsVault:
    def __init__(self, data_dir):
        canonical = os.path.normcase(str(Path(data_dir).resolve()))
        self.scope = hashlib.sha256(canonical.encode('utf-8')).hexdigest()

    def target(self, name):
        if name not in KEYS:
            raise ValueError('Unknown model key')
        return f'FateLoom/{self.scope}/{name}'

    @cached_property
    def api(self):
        if os.name != 'nt':
            raise OSError('Windows Credential Manager unavailable')
        dll = ct.WinDLL('advapi32', use_last_error=True)
        pointer = ct.POINTER(_Credential)
        dll.CredReadW.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, ct.POINTER(pointer))
        dll.CredReadW.restype = win.BOOL
        dll.CredWriteW.argtypes = (pointer, win.DWORD)
        dll.CredWriteW.restype = win.BOOL
        dll.CredFree.argtypes = (ct.c_void_p,)
        dll.CredFree.restype = None
        return dll

    def read(self, name):
        pointer = ct.POINTER(_Credential)()
        if not self.api.CredReadW(self.target(name), CRED_TYPE_GENERIC, 0, ct.byref(pointer)):
            if ct.get_last_error() == ERROR_NOT_FOUND:
                return None
            raise OSError('CredReadW failed')
        try:
            record = pointer.contents
            size = record.CredentialBlobSize
            if not record.CredentialBlob or not 0 < size <= MAX_BLOB or size % 2:
                raise ValueError('Invalid credential blob')
            value = ct.string_at(record.CredentialBlob, size).decode('utf-16-le')
            if not value.strip() or any(c in value for c in '\r\n\0'):
                raise ValueError('Invalid model key')
            return value
        finally:
            self.api.CredFree(pointer)

    def write(self, name, value):
        raw = value.encode('utf-16-le')
        if not 0 < len(raw) <= MAX_BLOB:
            raise ValueError('Invalid credential size')
        buf = ct.create_string_buffer(raw, len(raw))
        record = _Credential(Type=CRED_TYPE_GENERIC, TargetName=self.target(name),
                             UserName='FateLoom', Persist=CRED_PERSIST_LOCAL_MACHINE,
                             CredentialBlobSize=len(raw), CredentialBlob=ct.addressof(buf))
        try:
            if not self.api.CredWriteW(ct.byref(record), 0):
                raise OSError('CredWriteW failed')
        finally:
            ct.memset(buf, 0, len(raw))


def _read_secret(path):
    try:
        with Path(path).open(encoding='utf-8') as stream:
            raw = stream.read(65536)
        value = raw.removesuffix('\n')
        if len(raw) < 65536 and value.strip() and not any(c in value for c in '\0\r\n'):
            return value
    except (OSError, ValueError):
        pass
    return ''


def _legacy_entry(path, name):
    """Locate one literal assignment without expanding variables or normalizing CRLF."""
    if path.is_symlink():
        raise CredentialError(LEGACY_CHANGED)
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        return None
    text = original.decode('utf-8')
    parts = list(parse_stream(StringIO(text.removeprefix('\ufeff'))))
    matches = [part for part in parts if (part.key or '').upper() == name]
    if any(part.error for part in parts) or len(matches) > 1:
        raise CredentialError(LEGACY_CHANGED)
    if not matches or not matches[0].value:
        return None
    entry = matches[0]
    value = entry.value
    if (not value.strip() or '${' in value or any(c in value for c in '\r\n\0')
            or any('${' + name in (p.value or '').upper() for p in parts)):
        raise CredentialError(LEGACY_CHANGED)
    # python-dotenv includes preceding blank lines in each binding.
    raw = entry.original.string.rstrip('\r\n')
    blanks = raw[:max(raw.rfind('\n'), raw.rfind('\r')) + 1]
    remaining = ''.join(blanks if part is entry else part.original.string for part in parts)
    if text.startswith('\ufeff'):
        remaining = '\ufeff' + remaining
    return value, original, remaining.encode('utf-8')


class ModelCredentials:
    def __init__(self, data_dir, *, desktop, vault=None):
        self.env_path = Path(data_dir) / '.env'
        self.desktop = desktop
        self.vault = (vault or WindowsVault(data_dir)) if desktop else None
        self.sources = {}
        for name in KEYS:
            path = os.environ.get(name + '_FILE')
            if desktop:
                try:
                    value = self._vault_read(name)
                except CredentialError:
                    continue
                if value is not None:
                    self.sources[name] = 'vault'
                    os.environ[name] = value
                else:
                    self.sources[name] = 'env' if os.environ.get(name) else 'missing'
            elif path:
                value = _read_secret(path)
                self.sources[name] = 'file' if value else 'file_error'
                # Empty suppresses fallback when simulations call load_dotenv(override=False).
                os.environ[name] = value
            else:
                self.sources[name] = 'env' if os.environ.get(name) else 'missing'

    def _unavailable(self, name):
        self.sources[name] = 'vault_error'
        os.environ[name] = ''
        raise CredentialError(VAULT_ERROR) from None

    def _vault_read(self, name):
        try:
            return self.vault.read(name)
        except (OSError, ValueError, AttributeError, ct.ArgumentError):
            self._unavailable(name)

    def _store_verified(self, name, value):
        try:
            self.vault.write(name, value)
        except (OSError, ValueError, AttributeError, ct.ArgumentError):
            self._unavailable(name)
        if self._vault_read(name) != value:
            self._unavailable(name)
        self.sources[name] = 'vault'
        os.environ[name] = value

    def status(self):
        result = {'desktop': self.desktop}
        for name, source in self.sources.items():
            result[name.lower()] = {
                'source': source,
                'read_only': source in ('file', 'file_error', 'vault_error'),
            }
            if self.desktop:
                result[name.lower()]['legacy'] = self._legacy_status(name)
        return result

    def _legacy_status(self, name):
        try:
            entry = _legacy_entry(self.env_path, name)
        except (CredentialError, OSError, UnicodeError):
            return 'invalid'
        if not entry:
            return 'none'
        if entry[0] != os.environ.get(name):
            return 'conflict'
        return 'verified' if self.sources[name] == 'vault' else 'copy'

    def migrate(self, name, *, cleanup):
        if not self.desktop or name not in KEYS:
            raise CredentialError('仅 Windows 桌面版可迁移模型密钥。')
        if self.sources[name] == 'vault_error':
            raise CredentialError(VAULT_ERROR)
        entry = _legacy_entry(self.env_path, name)
        if not entry or entry[0] != os.environ.get(name):
            raise CredentialError(LEGACY_CHANGED)
        value, original, remaining = entry
        if not cleanup:
            # A stale settings drawer must never overwrite an existing vault entry.
            if self.sources[name] != 'env' or self._vault_read(name) is not None:
                raise CredentialError(LEGACY_CHANGED)
            self.save({name: value})
            return
        if self.sources[name] != 'vault':
            raise CredentialError(LEGACY_CHANGED)
        # Stage in the same directory, then re-check both sources before replacement.
        stream = NamedTemporaryFile(dir=self.env_path.parent, delete=False)
        staged = Path(stream.name)
        try:
            with stream:
                stream.write(remaining)
            if (self._vault_read(name) != value or self.env_path.is_symlink()
                    or self.env_path.read_bytes() != original):
                raise CredentialError(LEGACY_CHANGED)
            staged.replace(self.env_path)
        finally:
            staged.unlink(missing_ok=True)

    def save(self, changes):
        for name in changes:
            if self.sources[name] in ('file', 'file_error'):
                raise CredentialError('密钥由只读文件提供，请在服务器上修改并重启。')
            if self.sources[name] == 'vault_error':
                raise CredentialError(VAULT_ERROR)
            if self.desktop and len(changes[name].encode('utf-16-le')) > MAX_BLOB:
                raise CredentialError('密钥过长，无法保存到 Windows 凭据管理器。')
        for name, value in changes.items():
            if self.desktop:
                self._store_verified(name, value)
            else:
                set_key(self.env_path, name, value)
                self.sources[name] = 'env'
                os.environ[name] = value
