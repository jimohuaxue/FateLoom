"""Desktop data must survive updates and never depend on the install directory."""
import os
from pathlib import Path
import subprocess
import sys


def test_simulation_storage_uses_user_data(tmp_path):
    env = dict(os.environ, FATELOOM_DATA_DIR=str(tmp_path),
               FATELOOM_LOG_DIR=str(tmp_path / "logs"), TIMELINE_DATABASE_URL="none")
    subprocess.run([sys.executable, "-c", """
from app.config import Config
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import SimulationRunner
from pathlib import Path
assert Path(SimulationManager.SIMULATION_DATA_DIR).resolve() == Path(SimulationRunner.RUN_STATE_DIR).resolve() == Path(Config.DATA_DIR) / 'uploads' / 'simulations'
"""], cwd=Path(__file__).resolve().parents[1], env=env, check=True)
