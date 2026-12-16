"""MajlisSim: Gulf Arabic customer simulation and evaluation for AI agents."""

from .evaluate import evaluate_transcript, normalize, summarize
from .scenarios import get_scenario, list_scenarios

__version__ = "0.1.0"
__all__ = [
    "evaluate_transcript",
    "get_scenario",
    "list_scenarios",
    "normalize",
    "summarize",
    "__version__",
]
