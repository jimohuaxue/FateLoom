"""
FateLoom Backend - Flask应用工厂
"""

import os
import sys
import warnings
from copy import deepcopy

# 抑制 multiprocessing resource_tracker 的警告（来自第三方库如 transformers）
# 需要在所有其他导入之前设置
warnings.filterwarnings("ignore", message=".*resource_tracker.*")

from flask import Flask, request, send_from_directory
from flask_cors import CORS

from .config import Config
from .utils.logger import setup_logger, get_logger


SENSITIVE_KEYS = {'api_key', 'key', 'token', 'secret', 'password', 'authorization', 'llm_api_key'}


def _redact_sensitive(value):
    """递归脱敏请求日志中的密钥字段。"""
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if any(sensitive in key_text for sensitive in SENSITIVE_KEYS):
                redacted[key] = '***REDACTED***'
            else:
                redacted[key] = _redact_sensitive(item)
        return redacted
    if isinstance(value, list):
        return [_redact_sensitive(item) for item in value]
    return value


def create_app(config_class=Config):
    """Flask应用工厂函数"""
    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_class)
    from . import writing_store
    mode = app.config['STORAGE']
    if mode == 'auto' and (app.config['TIMELINE_DATABASE_URL'] or app.config['LOCAL_GRAPH_DIR']):
        # Existing custom graph paths and external timelines need an explicit migration.
        mode = 'files'
    if mode in ('postgres', 'sqlite') and app.config['LOCAL_GRAPH_DIR']:
        raise RuntimeError('Migrate custom graph files to local_graphs before enabling SQL storage')
    writing_store.configure(app.config['UPLOAD_FOLDER'], mode, app.config['DATABASE_URL'])
    
    # 设置JSON编码：确保中文直接显示（而不是 \uXXXX 格式）
    # Flask >= 2.3 使用 app.json.ensure_ascii，旧版本使用 JSON_AS_ASCII 配置
    if hasattr(app, 'json') and hasattr(app.json, 'ensure_ascii'):
        app.json.ensure_ascii = False
    
    # 设置日志
    logger = setup_logger('fateloom')
    
    # 只在 reloader 子进程中打印启动信息（避免 debug 模式下打印两次）
    is_reloader_process = os.environ.get('WERKZEUG_RUN_MAIN') == 'true'
    debug_mode = app.config.get('DEBUG', False)
    should_log_startup = not debug_mode or is_reloader_process
    
    if should_log_startup:
        logger.info("=" * 50)
        logger.info("FateLoom Backend 启动中...")
        logger.info("=" * 50)
    
    # 启用CORS：开发默认允许 localhost，生产应通过 CORS_ORIGINS 指定前端域名
    CORS(app, resources={r"/api/*": {"origins": app.config.get('CORS_ORIGINS', [])}})
    
    # 注册模拟进程清理函数（确保服务器关闭时终止所有模拟进程）
    from .services.simulation_runner import SimulationRunner
    SimulationRunner.register_cleanup()
    if should_log_startup:
        logger.info("已注册模拟进程清理函数")
    
    # 请求日志中间件
    @app.before_request
    def log_request():
        logger = get_logger('fateloom.request')
        logger.debug(f"请求: {request.method} {request.path}")
        if (request.blueprint != 'settings' and request.endpoint != 'novel.rewrite_chapter_selection'
                and request.content_type and 'json' in request.content_type):
            payload = request.get_json(silent=True)
            logger.debug(f"请求体: {_redact_sensitive(deepcopy(payload))}")
    
    @app.after_request
    def log_response(response):
        logger = get_logger('fateloom.request')
        logger.debug(f"响应: {response.status_code}")
        return response
    
    # 注册蓝图
    from .api import graph_bp, simulation_bp, report_bp, novel_bp, settings_bp, system_bp
    app.register_blueprint(graph_bp, url_prefix='/api/graph')
    app.register_blueprint(simulation_bp, url_prefix='/api/simulation')
    app.register_blueprint(report_bp, url_prefix='/api/report')
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    app.register_blueprint(settings_bp, url_prefix='/api/settings')
    app.register_blueprint(system_bp, url_prefix='/api/system')

    # 初始化长篇时间线数据库（如果启用了 PostgreSQL）
    try:
        from .services.longform_timeline_store import LongformTimelineStore
        if not writing_store.current:
            LongformTimelineStore.initialize()
    except Exception as exc:
        logger.warning(f"长篇时间线数据库初始化跳过: {exc}")
    
    # 健康检查
    @app.route('/health')
    def health():
        return {'status': 'ok', 'service': 'FateLoom Backend'}

    frontend_dist = os.environ.get('FATELOOM_FRONTEND_DIST')
    if not frontend_dist:
        resource_root = getattr(
            sys,
            '_MEIPASS',
            os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')),
        )
        frontend_dist = os.path.join(resource_root, 'frontend', 'dist')

    if os.path.isdir(frontend_dist):
        @app.route('/')
        def serve_frontend_index():
            return send_from_directory(frontend_dist, 'index.html')

        @app.route('/<path:path>')
        def serve_frontend_asset(path):
            target = os.path.join(frontend_dist, path)
            if os.path.isfile(target):
                return send_from_directory(frontend_dist, path)
            return send_from_directory(frontend_dist, 'index.html')
    
    if should_log_startup:
        logger.info("FateLoom Backend 启动完成")
    
    return app
