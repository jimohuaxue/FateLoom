"""Detect optional runtime packages without importing PyTorch or loading models."""
from importlib import util


def social_simulation_available() -> bool:
    return all(util.find_spec(name) is not None
               for name in ('oasis', 'camel', 'torch', 'sentence_transformers'))
