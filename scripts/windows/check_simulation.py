"""Exercise the installed full edition without contacting a model provider."""
from contextlib import closing
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from build_desktop import download


class OfflineModel(BaseHTTPRequestHandler):
    """One deterministic tool choice, never forward the request."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path != '/v1/chat/completions' or self.server.calls:
            self.send_error(400)
            return
        tools = [item['function'] for item in payload['tools']]
        if any(t.get('strict') for t in tools) or not any(t['name'] == 'create_post' for t in tools):
            self.send_error(400)
            return
        self.server.calls += 1
        post = {'name': 'create_post', 'arguments': json.dumps({'content': '已核对时刻表。'})}
        message = {'role': 'assistant', 'content': None,
                   'tool_calls': [{'id': 'call_probe', 'type': 'function', 'function': post}]}
        body = json.dumps({'id': 'offline', 'object': 'chat.completion', 'created': 1,
                           'model': payload['model'], 'choices': [
                               {'index': 0, 'message': message, 'finish_reason': 'tool_calls'}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(engine, folder, python):
    cache = folder / 'tokens'
    cache.mkdir()
    # tiktoken caches its public vocabulary by URL. SHA-256 verifies the data.
    url = 'https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken'
    download(url, cache / hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest(),
             '446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d')
    profiles = [dict(username='ferry', bio='摆渡人', persona='检查船期', mbti='ISTJ', age=35,
                     gender='male', country='China')]
    seeds = ['今日渡口开放。', '请检查时刻表。']
    config = dict(simulation_id='offline', agent_configs=[
        dict(agent_id=0, entity_name='摆渡人', active_hours=[0], activity_level=1)],
        time_config=dict(total_simulation_hours=2, minutes_per_round=60, peak_hours=[],
                         off_peak_hours=[], agents_per_hour_min=1, agents_per_hour_max=1),
        event_config=dict(initial_posts=[dict(poster_agent_id=0, content=s) for s in seeds]))
    path = folder / 'simulation_config.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    (folder / 'reddit_profiles.json').write_text(json.dumps(profiles), encoding='utf-8')
    with HTTPServer(('127.0.0.1', 0), OfflineModel) as server:
        server.calls = 0
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'LANG') if k in os.environ}
        env.update(HOME=str(folder), USERPROFILE=str(folder), HF_HOME=str(folder / 'hf'),
                   HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TIKTOKEN_CACHE_DIR=str(cache),
                   LLM_MODEL_NAME='DeepSeek-offline', LLM_API_KEY='offline',
                   LLM_BASE_URL=f'http://127.0.0.1:{server.server_port}/v1',
                   OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', NO_PROXY='127.0.0.1',
                   HTTPS_PROXY='http://127.0.0.1:1', HTTP_PROXY='http://127.0.0.1:1')
        try:
            subprocess.run([python, '-I', '-B', '-X', 'utf8', '-u',
                            engine / 'backend/scripts/run_parallel_simulation.py', '--config', path,
                            '--max-rounds', '1', '--reddit-only', '--no-wait'],
                           env=env, cwd=folder, timeout=210, check=True)
        finally:
            server.shutdown()
            thread.join(5)
        if server.calls != 1:
            raise RuntimeError('Expected one local action request')
    with closing(sqlite3.connect((folder/'reddit_simulation.db').as_uri()+'?mode=ro', uri=True)) as db:
        posts = [row[0] for row in db.execute('select content from post order by rowid')]
        if sorted(posts[:2]) != sorted(seeds) or posts[2:] != ['已核对时刻表。']:
            raise RuntimeError('Unexpected simulated posts')
    events = [json.loads(line) for line in (folder/'reddit/actions.jsonl').read_text(encoding='utf-8').splitlines()]
    if ([e['round'] for e in events if e.get('action_type')=='CREATE_POST'] != [0, 0, 1]
            or events[-1].get('total_actions') != 3 or events[0].get('total_rounds') != 1):
        raise RuntimeError('Unexpected simulation counters')
    print('PASS OASIS local model fixture, two seed posts, one agent action, database and log match')


if __name__ == '__main__':
    engine = Path(sys.argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix='模拟 ') as temp:
        check(engine, Path(temp), engine / 'runtime/python.exe')
