"""
配置管理
从部署环境、数据目录和本机凭据加载配置
"""

import os
import sys
from dotenv import load_dotenv

from .model_credentials import ModelCredentials

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_ROOT, '..'))
RESOURCE_ROOT = getattr(sys, '_MEIPASS', PROJECT_ROOT)


def _default_data_dir() -> str:
    if os.environ.get('FATELOOM_DATA_DIR'):
        return os.environ['FATELOOM_DATA_DIR']
    if getattr(sys, 'frozen', False):
        if sys.platform == 'win32':
            base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
            return os.path.join(base, 'FateLoom')
        return os.path.join(os.path.expanduser('~'), '.fateloom')
    return BACKEND_ROOT


DATA_DIR = os.path.abspath(_default_data_dir())
_desktop = os.environ.pop('FATELOOM_WINDOW_SERVER', '') == '1'

# 加载项目根目录的 .env 文件
# 路径: 项目根目录 .env (相对于 backend/app/config.py)
project_root_env = os.path.join(PROJECT_ROOT, '.env')
data_dir_env = os.path.join(DATA_DIR, '.env')

# Explicit deployment and offline migration destinations take precedence over
# stale storage options. Model settings saved from the UI retain their priority.
_storage_env = {key: os.environ[key] for key in (
    'FATELOOM_STORAGE', 'FATELOOM_DATABASE_URL', 'FATELOOM_TARGET_DATABASE_URL',
    'FATELOOM_UPLOAD_FOLDER', 'TIMELINE_DATABASE_URL', 'LOCAL_GRAPH_DIR',
    'LLM_API_KEY_FILE', 'LLM_BOOST_API_KEY_FILE',
) if key in os.environ}
if os.path.exists(data_dir_env):
    load_dotenv(data_dir_env, override=True, encoding='utf-8-sig')
elif os.path.exists(project_root_env):
    load_dotenv(project_root_env, override=True, encoding='utf-8-sig')
else:
    # 如果根目录没有 .env，尝试加载环境变量（用于生产环境）
    load_dotenv(override=True)
os.environ.update(_storage_env)
os.environ.pop('FATELOOM_WINDOW_SERVER', None)
credentials = ModelCredentials(DATA_DIR, desktop=_desktop)


def _env_int(name: str, default: int, minimum=None, maximum=None) -> int:
    """Read an integer env var with safe fallback and optional bounds."""
    raw = os.environ.get(name)
    try:
        value = int(raw) if raw not in (None, '') else default
    except (TypeError, ValueError):
        value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _env_float(name: str, default: float, minimum=None, maximum=None) -> float:
    """Read a float env var with safe fallback and optional bounds."""
    raw = os.environ.get(name)
    try:
        value = float(raw) if raw not in (None, '') else default
    except (TypeError, ValueError):
        value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _env_bool(name: str, default: bool = False) -> bool:
    """Read a boolean env var with common truthy/falsey spellings."""
    raw = os.environ.get(name)
    if raw is None or raw == '':
        return default
    return str(raw).strip().lower() in {'1', 'true', 'yes', 'y', 'on'}


class Config:
    """Flask配置类"""

    # Flask配置
    SECRET_KEY = os.environ.get('SECRET_KEY', '')
    DEBUG = os.environ.get('FLASK_DEBUG', 'True').lower() == 'true'
    ENV = os.environ.get('FLASK_ENV', 'development').lower()
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.environ.get(
            'CORS_ORIGINS',
            'http://localhost:3000,http://localhost:3001'
        ).split(',')
        if origin.strip()
    ]

    # JSON配置 - 禁用ASCII转义，让中文直接显示（而不是 \uXXXX 格式）
    JSON_AS_ASCII = False

    # LLM配置（统一使用OpenAI格式）
    LLM_API_KEY = os.environ.get('LLM_API_KEY')
    LLM_BOOST_API_KEY = os.environ.get('LLM_BOOST_API_KEY')
    LLM_BASE_URL = os.environ.get('LLM_BASE_URL', 'https://api.openai.com/v1')
    LLM_MODEL_NAME = os.environ.get('LLM_MODEL_NAME', 'gpt-4o-mini')
    LLM_TIMEOUT_SECONDS = _env_float('LLM_TIMEOUT_SECONDS', 1800.0, minimum=1.0, maximum=3600.0)
    # Per-request output token cap. This is not the context window; it limits how much
    # text the model may generate in one response. Large-context models still need an
    # adequate output cap for long chapters/reports.
    LLM_MAX_TOKENS = _env_int('LLM_MAX_TOKENS', 24000, minimum=256, maximum=128000)
    # Stream model output by default. This is especially important for long chapter
    # JSON responses behind providers/CDNs with short non-streaming read timeouts.
    LLM_STREAM_OUTPUT = _env_bool('LLM_STREAM_OUTPUT', True)
    LLM_DISABLE_THINKING = _env_bool('LLM_DISABLE_THINKING', False)

    # 图谱存储已本地化，不再需要 Zep 配置。
    LOCAL_GRAPH_DIR = os.environ.get('LOCAL_GRAPH_DIR')
    LOCAL_GRAPH_MAX_LLM_CHUNKS = _env_int('LOCAL_GRAPH_MAX_LLM_CHUNKS', 5000, minimum=0, maximum=10000)
    LOCAL_GRAPH_EXTRACT_BATCH_CHARS = _env_int('LOCAL_GRAPH_EXTRACT_BATCH_CHARS', 24000, minimum=500, maximum=200000)

    # 文件上传配置
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
    DATA_DIR = DATA_DIR
    UPLOAD_FOLDER = os.environ.get('FATELOOM_UPLOAD_FOLDER') or os.path.join(DATA_DIR, 'uploads')
    ALLOWED_EXTENSIONS = {'pdf', 'md', 'txt', 'markdown'}

    # 文本处理配置
    DEFAULT_CHUNK_SIZE = _env_int('DEFAULT_CHUNK_SIZE', 1600, minimum=100, maximum=20000)  # 默认切块大小
    DEFAULT_CHUNK_OVERLAP = _env_int('DEFAULT_CHUNK_OVERLAP', 240, minimum=0, maximum=10000)  # 默认重叠大小

    # OASIS模拟配置
    OASIS_DEFAULT_MAX_ROUNDS = _env_int('OASIS_DEFAULT_MAX_ROUNDS', 200, minimum=1, maximum=10000)
    OASIS_SIMULATION_DATA_DIR = os.path.join(UPLOAD_FOLDER, 'simulations')

    # OASIS平台可用动作配置
    OASIS_TWITTER_ACTIONS = [
        'CREATE_POST', 'LIKE_POST', 'REPOST', 'FOLLOW', 'DO_NOTHING', 'QUOTE_POST'
    ]
    OASIS_REDDIT_ACTIONS = [
        'LIKE_POST', 'DISLIKE_POST', 'CREATE_POST', 'CREATE_COMMENT',
        'LIKE_COMMENT', 'DISLIKE_COMMENT', 'SEARCH_POSTS', 'SEARCH_USER',
        'TREND', 'REFRESH', 'DO_NOTHING', 'FOLLOW', 'MUTE'
    ]

    # Report Agent配置
    REPORT_AGENT_MAX_TOOL_CALLS = _env_int('REPORT_AGENT_MAX_TOOL_CALLS', 12, minimum=0, maximum=50)
    REPORT_AGENT_MIN_TOOL_CALLS = _env_int('REPORT_AGENT_MIN_TOOL_CALLS', 6, minimum=0, maximum=50)
    REPORT_AGENT_MAX_REFLECTION_ROUNDS = _env_int('REPORT_AGENT_MAX_REFLECTION_ROUNDS', 8, minimum=1, maximum=50)
    REPORT_AGENT_MAX_CHAT_TOOL_CALLS = _env_int('REPORT_AGENT_MAX_CHAT_TOOL_CALLS', 5, minimum=0, maximum=20)
    REPORT_AGENT_TEMPERATURE = _env_float('REPORT_AGENT_TEMPERATURE', 0.35, minimum=0.0, maximum=2.0)

    # 小说引擎配置
    NOVEL_CHAPTER_AGENT_TEMPERATURE = _env_float('NOVEL_CHAPTER_AGENT_TEMPERATURE', 0.6, minimum=0.0, maximum=2.0)
    NOVEL_CHAPTER_MAX_TOOL_CALLS = _env_int('NOVEL_CHAPTER_MAX_TOOL_CALLS', 12, minimum=0, maximum=50)
    # Dedicated cap for long-form chapter drafting and style polishing. Set to 0 to
    # fall back to LLM_MAX_TOKENS. 24000 is a practical default for ~6000 Chinese
    # characters plus JSON metadata on high-output models.
    NOVEL_CHAPTER_DRAFT_MAX_TOKENS = _env_int('NOVEL_CHAPTER_DRAFT_MAX_TOKENS', 24000, minimum=0, maximum=128000)
    # For providers behind short read-timeout proxies, generate long chapters scene-by-scene.
    # 0 disables proactive chunking and only falls back after timeout/failure.
    NOVEL_CHAPTER_CHUNKED_WORD_THRESHOLD = _env_int('NOVEL_CHAPTER_CHUNKED_WORD_THRESHOLD', 3200, minimum=0, maximum=50000)
    NOVEL_CHARACTER_GENERATOR_TEMPERATURE = _env_float('NOVEL_CHARACTER_GENERATOR_TEMPERATURE', 0.72, minimum=0.0, maximum=2.0)

    # 模拟配置生成参数
    SIMULATION_CONFIG_MAX_CONTEXT_LENGTH = _env_int('SIMULATION_CONFIG_MAX_CONTEXT_LENGTH', 200000, minimum=1000, maximum=500000)
    SIMULATION_CONFIG_AGENTS_PER_BATCH = _env_int('SIMULATION_CONFIG_AGENTS_PER_BATCH', 5, minimum=1, maximum=200)
    STORAGE = os.environ.get('FATELOOM_STORAGE', 'auto').strip().lower()
    DATABASE_URL = os.environ.get('FATELOOM_DATABASE_URL', '')
    NOVEL_CHAPTERS_DIR = os.path.join(UPLOAD_FOLDER, 'novel_chapters')
    NOVEL_PROJECTS_DIR = os.path.join(UPLOAD_FOLDER, 'novel_projects')

    # 仅供旧文件库使用的独立时间线。SQL 书库统一使用 DATABASE_URL 或 SQLite。
    _TIMELINE_DATABASE_URL_RAW = os.environ.get(
        'TIMELINE_DATABASE_URL',
        'none'
    ).strip()
    TIMELINE_DATABASE_URL = '' if _TIMELINE_DATABASE_URL_RAW.lower() in {'', 'none', 'off', 'false', '0'} else _TIMELINE_DATABASE_URL_RAW

    @classmethod
    def validate(cls):
        """验证必要配置"""
        errors = []
        if not cls.LLM_API_KEY:
            errors.append("LLM_API_KEY 未配置")
        if not cls.DEBUG and not cls.SECRET_KEY:
            errors.append("生产/非 DEBUG 模式必须配置 SECRET_KEY")
        return errors
