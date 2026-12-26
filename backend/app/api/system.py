"""
System status endpoints for the home page.
"""

from flask import jsonify
from openai import OpenAI

from . import system_bp
from ..config import Config
from .. import writing_store
from ..services.capabilities import social_simulation_available
from ..services.longform_timeline_store import LongformTimelineStore


def _database_status():
    db = writing_store.current
    if db:
        try:
            with db.transaction(write=False):
                db.query('SELECT 1 FROM fl_documents LIMIT 1')
            return {'connected': True, 'label': db.engine, 'message': 'Library database connected'}
        except Exception:
            return {'connected': False, 'label': db.engine, 'message': 'Library database unavailable'}
    if not getattr(Config, "TIMELINE_DATABASE_URL", ""):
        return {
            "connected": False,
            "label": "disabled",
            "message": "TIMELINE_DATABASE_URL is disabled",
        }

    if not LongformTimelineStore.is_available():
        return {
            "connected": False,
            "label": "unavailable",
            "message": "database driver unavailable",
        }

    conn = None
    try:
        conn = LongformTimelineStore._connect()
        if not conn:
            raise RuntimeError("database connection unavailable")
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return {
            "connected": True,
            "label": "connected",
            "message": "database connected",
        }
    except Exception as exc:
        return {
            "connected": False,
            "label": "disconnected",
            "message": str(exc),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _llm_status():
    if not Config.LLM_API_KEY:
        return {
            "connected": False,
            "label": "missing_key",
            "message": "LLM_API_KEY is not configured",
        }

    try:
        client = OpenAI(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            timeout=5,
            max_retries=0,
        )
        client.models.list()
        return {
            "connected": True,
            "label": "connected",
            "message": "LLM API connected",
        }
    except Exception:
        return {
            "connected": False,
            "label": "disconnected",
            "message": "Model connection failed",
        }


@system_bp.route('/status', methods=['GET'])
def get_system_status():
    return jsonify({
        "success": True,
        "data": {
            "database": _database_status(),
            "llm_api": _llm_status(),
        }
    })


@system_bp.get('/capabilities')
def get_capabilities():
    """Fast local check, independent of database and model API availability."""
    return jsonify(success=True, data={'social_simulation': social_simulation_available()})


@system_bp.get('/ready')
def readiness():
    """Database readiness for service orchestration. Never contact model providers."""
    if writing_store.current is None:
        return jsonify(status='ok', storage='files')
    status = _database_status()
    if status['connected']:
        return jsonify(status='ok', storage=status['label'])
    return jsonify(status='unavailable', storage=status['label']), 503
