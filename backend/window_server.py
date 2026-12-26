"""Private loopback server for the FateLoom desktop window."""
import logging
import os
from pathlib import Path
import secrets
import sys
import threading


def read_nonce(stream):
    # Framework's redirected StreamWriter may emit a UTF-8 preamble before
    # our ASCII bytes. Accept one preamble, never extra or non-hex data.
    nonce = stream.readline(80).removeprefix(b'\xef\xbb\xbf').rstrip(b'\r\n')
    if len(nonce) != 64 or any(c not in b'0123456789abcdef' for c in nonce):
        raise ValueError('Start the desktop application using FateLoom.exe')
    return nonce


def serve():
    nonce = read_nonce(sys.stdin.buffer)
    console = sys.stdout
    sys.stdout = sys.stderr
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    data = Path(os.environ['FATELOOM_DATA_DIR']).resolve()
    for directory in [data, data / 'uploads', data / 'logs']:
        directory.mkdir(parents=True, exist_ok=True)
    os.environ.update(FATELOOM_DATA_DIR=str(data), FATELOOM_LOG_DIR=str(data / 'logs'),
                      FATELOOM_WINDOW_SERVER='1',
                      FATELOOM_UPLOAD_FOLDER=str(data / 'uploads'),
                      FATELOOM_FRONTEND_DIST=str(root.parent / 'frontend' / 'dist'),
                      FATELOOM_LOCALES_DIR=str(root.parent / 'locales'),
                      FLASK_DEBUG='false', FLASK_ENV='production', CORS_ORIGINS='',
                      TIMELINE_DATABASE_URL='none', SECRET_KEY=secrets.token_hex(32),
                      PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', PYTHONNOUSERSITE='1')
    if not (data / '.env').exists():
        (data / '.env').touch(mode=0o600, exist_ok=True)
    from werkzeug.serving import make_server
    from app import create_app

    if not (root.parent / 'frontend' / 'dist' / 'index.html').is_file():
        raise FileNotFoundError('Missing desktop web assets')
    app = create_app()
    app.config['DEBUG'] = False
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    for logger in logging.root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger) and logger.name.startswith('fateloom'):
            logger.setLevel(logging.INFO)
    inner = app.wsgi_app

    def window_only(environ, start_response):
        provided = environ.get('HTTP_X_FATELOOM_WINDOW', '').encode('utf-8')
        if not secrets.compare_digest(provided, nonce):
            start_response('403 Forbidden', [('Content-Type', 'text/plain')])
            return [b'Use the FateLoom desktop app.']
        return inner(environ, start_response)

    app.wsgi_app = window_only
    with make_server('127.0.0.1', 0, app, threaded=True) as server:
        def stop_on_eof():
            try:
                sys.stdin.buffer.read(1)
            finally:
                server.shutdown()
        threading.Thread(target=stop_on_eof, daemon=True).start()
        print('READY', server.server_port, file=console, flush=True)
        server.serve_forever(poll_interval=0.2)


if __name__ == '__main__':
    serve()
