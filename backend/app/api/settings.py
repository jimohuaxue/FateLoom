import os
from functools import wraps
from threading import RLock
from urllib.parse import quote, urlparse, urlunparse
from flask import current_app, request, jsonify
from dotenv import set_key
from openai import OpenAI
from . import settings_bp
from ..config import Config, credentials
from ..model_credentials import CredentialError, KEYS
from .. import writing_store


_settings_lock = RLock()


def _serialized(view):
    @wraps(view)
    def wrapped(**kwargs):
        with _settings_lock:
            try:
                return view(**kwargs)
            except CredentialError as exc:
                return jsonify(success=False, error=str(exc)), 409
            except (OSError, UnicodeError):
                return jsonify(success=False, error='无法读写设置，请检查文件权限。'), 503
    return wrapped


def _sync_keys():
    for name in KEYS:
        value = os.environ.get(name, '')
        setattr(Config, name, value)
        current_app.config[name] = value


def _mask_key(key):
    return '****' if key else ''


def _resolve(form_val, config_val):
    """Use form value if it's a real new value, otherwise fall back to config."""
    if form_val and '****' not in form_val:
        return form_val
    return config_val or ''


def _coerce_int(value, field, minimum=None, maximum=None):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f'{field} 必须是整数')
    if minimum is not None and parsed < minimum:
        raise ValueError(f'{field} 不能小于 {minimum}')
    if maximum is not None and parsed > maximum:
        raise ValueError(f'{field} 不能大于 {maximum}')
    return parsed


def _coerce_float(value, field, minimum=None, maximum=None):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{field} 必须是数字')
    if minimum is not None and parsed < minimum:
        raise ValueError(f'{field} 不能小于 {minimum}')
    if maximum is not None and parsed > maximum:
        raise ValueError(f'{field} 不能大于 {maximum}')
    return parsed


def _save_env_value(env_path, env_var, value):
    text_value = str(value)
    set_key(env_path, env_var, text_value)
    setattr(Config, env_var, value)
    os.environ[env_var] = text_value


def _setting_value(name):
    return getattr(Config, name)


def _parse_timeline_database_url(raw_url):
    if not raw_url:
        return {
            'host': '',
            'port': '',
            'database': '',
            'username': '',
            'password': '',
        }

    parsed = urlparse(raw_url)
    database = parsed.path.lstrip('/') if parsed.path else ''
    return {
        'host': parsed.hostname or '',
        'port': str(parsed.port or ''),
        'database': database,
        'username': parsed.username or '',
        'password': parsed.password or '',
    }


def _build_timeline_database_url(host, port, base_url=None):
    source = _parse_timeline_database_url(base_url or Config.TIMELINE_DATABASE_URL)

    final_host = (host or source['host'] or 'localhost').strip()
    if not final_host:
        raise ValueError('数据库地址不能为空')

    final_port = (port or source['port'] or '5432').strip()
    if not final_port.isdigit():
        raise ValueError('数据库端口必须是数字')

    port_num = int(final_port)
    if port_num <= 0 or port_num > 65535:
        raise ValueError('数据库端口必须在 1-65535 之间')

    username = source['username'] or os.environ.get('POSTGRES_USER', 'fateloom')
    password = source['password'] or os.environ.get('POSTGRES_PASSWORD', 'fateloom')
    database = source['database'] or os.environ.get('POSTGRES_DB', 'fateloom')

    auth = ''
    if username:
        auth = quote(username, safe='')
        if password:
            auth += ':' + quote(password, safe='')
        auth += '@'

    netloc = f'{auth}{final_host}:{port_num}'
    return urlunparse(('postgresql', netloc, f'/{database}', '', '', ''))


@settings_bp.route('', methods=['GET'])
@_serialized
def get_settings():
    timeline_db = _parse_timeline_database_url('' if writing_store.current else Config.TIMELINE_DATABASE_URL)
    return jsonify({
        'success': True,
        'data': {
            'credentials': credentials.status(),
            'llm_api_key': _mask_key(Config.LLM_API_KEY),
            'llm_base_url': Config.LLM_BASE_URL or '',
            'llm_model_name': Config.LLM_MODEL_NAME or '',
            'llm_timeout_seconds': Config.LLM_TIMEOUT_SECONDS,
            'llm_max_tokens': Config.LLM_MAX_TOKENS,
            'has_llm_key': bool(Config.LLM_API_KEY),
            'storage_engine': writing_store.current.engine if writing_store.current else 'files',
            'timeline_database_host': timeline_db['host'],
            'timeline_database_port': timeline_db['port'],
            'local_graph_dir': Config.LOCAL_GRAPH_DIR or '',
            'local_graph_max_llm_chunks': Config.LOCAL_GRAPH_MAX_LLM_CHUNKS,
            'local_graph_extract_batch_chars': Config.LOCAL_GRAPH_EXTRACT_BATCH_CHARS,
            'default_chunk_size': Config.DEFAULT_CHUNK_SIZE,
            'default_chunk_overlap': Config.DEFAULT_CHUNK_OVERLAP,
            'oasis_default_max_rounds': Config.OASIS_DEFAULT_MAX_ROUNDS,
            'llm_boost_api_key': _mask_key(Config.LLM_BOOST_API_KEY),
            'llm_boost_base_url': os.environ.get('LLM_BOOST_BASE_URL', ''),
            'llm_boost_model_name': os.environ.get('LLM_BOOST_MODEL_NAME', ''),
            'has_llm_boost_key': bool(Config.LLM_BOOST_API_KEY),
            'report_agent_max_tool_calls': Config.REPORT_AGENT_MAX_TOOL_CALLS,
            'report_agent_min_tool_calls': Config.REPORT_AGENT_MIN_TOOL_CALLS,
            'report_agent_max_reflection_rounds': Config.REPORT_AGENT_MAX_REFLECTION_ROUNDS,
            'report_agent_max_chat_tool_calls': Config.REPORT_AGENT_MAX_CHAT_TOOL_CALLS,
            'report_agent_temperature': Config.REPORT_AGENT_TEMPERATURE,
            'novel_chapter_agent_temperature': Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
            'novel_chapter_max_tool_calls': Config.NOVEL_CHAPTER_MAX_TOOL_CALLS,
            'novel_chapter_draft_max_tokens': Config.NOVEL_CHAPTER_DRAFT_MAX_TOKENS,
            'novel_character_generator_temperature': Config.NOVEL_CHARACTER_GENERATOR_TEMPERATURE,
            'simulation_config_max_context_length': Config.SIMULATION_CONFIG_MAX_CONTEXT_LENGTH,
            'simulation_config_agents_per_batch': Config.SIMULATION_CONFIG_AGENTS_PER_BATCH,
        }
    })


@settings_bp.route('', methods=['POST'])
@_serialized
def save_settings():
    data = request.get_json() or {}
    if not isinstance(data, dict):
        return jsonify(success=False, error='设置格式错误'), 400

    env_path = os.path.join(Config.DATA_DIR, '.env')
    os.makedirs(Config.DATA_DIR, exist_ok=True)

    changes = {}
    for name in KEYS:
        value = data.get(name.lower())
        if value is None:
            continue
        if not isinstance(value, str) or any(c in value for c in '\0\r\n'):
            return jsonify(success=False, error='密钥必须是单行文本。'), 400
        if value.strip() and '****' not in value:
            changes[name] = value.strip()

    string_field_map = {
        'llm_base_url': 'LLM_BASE_URL',
        'llm_model_name': 'LLM_MODEL_NAME',
        'local_graph_dir': 'LOCAL_GRAPH_DIR',
        'llm_boost_base_url': 'LLM_BOOST_BASE_URL',
        'llm_boost_model_name': 'LLM_BOOST_MODEL_NAME',
    }

    updates = {}
    for field, env_var in string_field_map.items():
        if field not in data or (field == 'local_graph_dir' and writing_store.current):
            continue
        value = data.get(field, '')
        if value is None or '****' in str(value):
            continue
        updates[env_var] = str(value).strip()

    numeric_fields = {
        'llm_timeout_seconds': ('LLM_TIMEOUT_SECONDS', _coerce_float, 1, 3600),
        'llm_max_tokens': ('LLM_MAX_TOKENS', _coerce_int, 256, 128000),
        'local_graph_max_llm_chunks': ('LOCAL_GRAPH_MAX_LLM_CHUNKS', _coerce_int, 0, 10000),
        'local_graph_extract_batch_chars': ('LOCAL_GRAPH_EXTRACT_BATCH_CHARS', _coerce_int, 500, 200000),
        'default_chunk_size': ('DEFAULT_CHUNK_SIZE', _coerce_int, 100, 20000),
        'default_chunk_overlap': ('DEFAULT_CHUNK_OVERLAP', _coerce_int, 0, 10000),
        'oasis_default_max_rounds': ('OASIS_DEFAULT_MAX_ROUNDS', _coerce_int, 1, 10000),
        'report_agent_max_tool_calls': ('REPORT_AGENT_MAX_TOOL_CALLS', _coerce_int, 0, 50),
        'report_agent_min_tool_calls': ('REPORT_AGENT_MIN_TOOL_CALLS', _coerce_int, 0, 50),
        'report_agent_max_reflection_rounds': ('REPORT_AGENT_MAX_REFLECTION_ROUNDS', _coerce_int, 1, 50),
        'report_agent_max_chat_tool_calls': ('REPORT_AGENT_MAX_CHAT_TOOL_CALLS', _coerce_int, 0, 20),
        'report_agent_temperature': ('REPORT_AGENT_TEMPERATURE', _coerce_float, 0, 2),
        'novel_chapter_agent_temperature': ('NOVEL_CHAPTER_AGENT_TEMPERATURE', _coerce_float, 0, 2),
        'novel_chapter_max_tool_calls': ('NOVEL_CHAPTER_MAX_TOOL_CALLS', _coerce_int, 0, 50),
        'novel_chapter_draft_max_tokens': ('NOVEL_CHAPTER_DRAFT_MAX_TOKENS', _coerce_int, 0, 128000),
        'novel_character_generator_temperature': ('NOVEL_CHARACTER_GENERATOR_TEMPERATURE', _coerce_float, 0, 2),
        'simulation_config_max_context_length': ('SIMULATION_CONFIG_MAX_CONTEXT_LENGTH', _coerce_int, 1000, 500000),
        'simulation_config_agents_per_batch': ('SIMULATION_CONFIG_AGENTS_PER_BATCH', _coerce_int, 1, 200),
    }

    parsed_numeric_values = {}
    try:
        for field, (env_var, caster, minimum, maximum) in numeric_fields.items():
            if field not in data or data.get(field) in (None, ''):
                continue
            parsed_numeric_values[env_var] = caster(data.get(field), field, minimum, maximum)
    except ValueError as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400

    current_chunk_size = int(data.get('default_chunk_size', Config.DEFAULT_CHUNK_SIZE) or Config.DEFAULT_CHUNK_SIZE)
    current_chunk_overlap = int(data.get('default_chunk_overlap', Config.DEFAULT_CHUNK_OVERLAP) or Config.DEFAULT_CHUNK_OVERLAP)
    if current_chunk_overlap >= current_chunk_size:
        return jsonify({'success': False, 'error': 'default_chunk_overlap 必须小于 default_chunk_size'}), 400

    current_report_min = int(data.get('report_agent_min_tool_calls', Config.REPORT_AGENT_MIN_TOOL_CALLS) or Config.REPORT_AGENT_MIN_TOOL_CALLS)
    current_report_max = int(data.get('report_agent_max_tool_calls', Config.REPORT_AGENT_MAX_TOOL_CALLS) or Config.REPORT_AGENT_MAX_TOOL_CALLS)
    if current_report_min > current_report_max:
        return jsonify({'success': False, 'error': 'report_agent_min_tool_calls 不能大于 report_agent_max_tool_calls'}), 400

    updates.update(parsed_numeric_values)

    timeline_host = (data.get('timeline_database_host') or '').strip()
    timeline_port = (data.get('timeline_database_port') or '').strip()
    if not writing_store.current and (timeline_host or timeline_port):
        try:
            timeline_url = _build_timeline_database_url(timeline_host, timeline_port)
        except ValueError as exc:
            return jsonify({'success': False, 'error': str(exc)}), 400

        updates['TIMELINE_DATABASE_URL'] = timeline_url

    if changes:
        try:
            credentials.save(changes)
        finally:
            _sync_keys()
    for env_var, value in updates.items():
        _save_env_value(env_path, env_var, value)
        if env_var == 'LOCAL_GRAPH_DIR':
            Config.LOCAL_GRAPH_DIR = value or None

    return jsonify({'success': True})


@settings_bp.post('/credentials/copy', defaults={'cleanup': False})
@settings_bp.post('/credentials/cleanup', defaults={'cleanup': True})
@_serialized
def migrate_credential(cleanup):
    body = request.get_json(silent=True)
    fields = {name.lower(): name for name in KEYS}
    if not isinstance(body, dict) or body.get('key') not in tuple(fields):
        return jsonify(success=False, error='请选择主模型或加速模型密钥。'), 400
    if cleanup and body.get('confirm') is not True:
        return jsonify(success=False, error='请单独确认清理旧密钥。'), 400
    try:
        credentials.migrate(fields[body['key']], cleanup=cleanup)
    finally:
        _sync_keys()
    return jsonify(success=True, data=credentials.status())


@settings_bp.route('/fetch-models', methods=['POST'])
def fetch_models():
    data = request.get_json() or {}

    api_key = _resolve(data.get('api_key', ''), Config.LLM_API_KEY)
    base_url = _resolve(data.get('base_url', ''), Config.LLM_BASE_URL)

    if not api_key or not base_url:
        return jsonify({'success': False, 'error': 'Missing API key or Base URL'})

    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        models = client.models.list()
        model_ids = sorted([m.id for m in models.data])
        return jsonify({'success': True, 'data': {'models': model_ids}})
    except Exception:
        # Provider error bodies can include the submitted Authorization value.
        return jsonify(success=False, error='无法获取模型列表，请检查接口地址和密钥。')
