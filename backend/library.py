"""Offline FateLoom library management. Stop the writing server before use."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

# Works with -I and the private Windows runtime without installing a wheel.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.config import Config
from app import writing_store
from app.library_storage import export_tree, import_tree


def backup(source, archive):
    from app.library_backup import create_backup, verify_backup
    if not source.is_dir() or archive.is_relative_to(source):
        raise ValueError('Choose an existing library and a backup outside it')
    marker = source / '.fateloom-library'
    if marker.exists():
        engine = marker.read_text(encoding='ascii').split(':')[0]
        db = writing_store.configure(source, engine, Config.DATABASE_URL)
        with tempfile.TemporaryDirectory(dir=archive.parent) as stage:
            tree = Path(stage) / 'uploads'
            export_tree(db, tree)
            create_backup(tree, archive)
    else:
        if Config.STORAGE in ('sqlite', 'postgres') or (source / 'fateloom.sqlite3').exists():
            raise RuntimeError('Missing library identity. Check the selected uploads directory.')
        if Config.LOCAL_GRAPH_DIR:
            raise RuntimeError('First copy custom graphs into local_graphs in a staging copy and unset LOCAL_GRAPH_DIR')
        if Config.TIMELINE_DATABASE_URL:
            raise RuntimeError('Reconcile the legacy PostgreSQL timeline with local files before migration')
        create_backup(source, archive)
    verify_backup(archive)
    print('Verified backup:', archive)


def restore(archive, target, engine):
    from app.library_backup import restore_backup, _publish
    if target.exists() or target.is_symlink():
        raise ValueError('Restore requires a new directory')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        files = Path(tmp) / 'files'
        restore_backup(archive, files)
        if engine == 'files':
            _publish(files, target)
            return
        stage = Path(tmp) / 'sql'
        stage.mkdir(mode=0o700)
        dsn = os.environ.get('FATELOOM_TARGET_DATABASE_URL') or Config.DATABASE_URL
        db = writing_store.configure(stage, engine, dsn)
        if engine == 'postgres':
            # PG cannot atomically rename a directory. Keep the target offline
            # and return it to staging if commit fails after the rename.
            moved = False
            try:
                with db.transaction():
                    count = import_tree(db, files)
                    if target.exists():
                        raise FileExistsError(target)
                    _publish(stage, target)
                    moved = True
            except BaseException:
                if moved:
                    target.rename(stage)
                raise
        else:
            count = import_tree(db, files)
            with db.transaction(write=False):
                if db.query('PRAGMA integrity_check') != [('ok',)]:
                    raise RuntimeError('SQLite integrity check failed')
            if target.exists():
                raise FileExistsError(target)
            _publish(stage, target)
        print('Verified SQL records:', count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uploads', type=Path, default=Path(Config.UPLOAD_FOLDER),
                        help='Source uploads directory for backup or migration')
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('backup', 'verify', 'restore', 'migrate'):
        sub = commands.add_parser(action)
        if action == 'migrate':
            sub.add_argument('--backup', dest='archive', required=True, type=Path)
        else:
            sub.add_argument('archive', type=Path)
        if action in ('restore', 'migrate'):
            sub.add_argument('target', type=Path)
            sub.add_argument('--to', choices=['files', 'sqlite', 'postgres'], required=True)
    args = parser.parse_args()
    source = args.uploads.resolve()
    archive = args.archive.resolve()
    if args.action == 'verify':
        from app.library_backup import verify_backup
        verify_backup(archive)
        print('Verified backup:', archive)
        return
    if args.action in ('migrate', 'restore'):
        target = args.target.resolve()
        if args.target.is_symlink() or target.exists() or target.is_relative_to(source) or archive.is_relative_to(target):
            raise ValueError('Choose a new directory outside the source library and archive')
    if args.action in ('backup', 'migrate'):
        if archive.exists() or args.archive.is_symlink():
            raise ValueError('Choose a new backup filename')
        backup(source, archive)
    if args.action in ('restore', 'migrate'):
        restore(archive, target, args.to)
        print('Ready at', target, 'using', args.to, '(original library unchanged)')


if __name__ == '__main__':
    main()
