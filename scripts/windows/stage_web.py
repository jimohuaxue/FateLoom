"""Copy only app resources. Never copy local environment files or user content."""
from pathlib import Path
import re
import shutil
import sys


def stage(root, dest):
    target = dest / 'resources' / 'engine'
    for folder in ['backend/app', 'backend/scripts', 'backend/migrations', 'locales', 'frontend/dist']:
        shutil.copytree(root / folder, target / folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.env', '*.log', 'AGENTS.md'))
    for name in ('window_server.py', 'library.py'):
        shutil.copy2(root / 'backend' / name, target / 'backend')
    entry = target / 'frontend/dist/index.html'
    html = entry.read_text(encoding='utf-8')
    html = re.sub(r'\s*<link [^>]*https://fonts\.[^>]+>', '', html)
    entry.write_text(html, encoding='utf-8')
    shutil.copy2(root / 'docs/BACKUP.md', dest / 'BACKUP.md')
    for name in ['NOTICE', 'LICENSE']:
        shutil.copy2(root / name, dest / (name + '.txt'))
    for name in ['main.cjs','package.json','splash.html']:
        src = root / 'desktop' / name
        if src.exists():
            app = dest / 'resources/app'
            app.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, app / name)
            shutil.copy2(root / 'frontend/public/fateloom-icon.png', app / 'mark.png')


if __name__ == '__main__':
    stage(Path(__file__).resolve().parents[2], Path(sys.argv[1]).resolve())
