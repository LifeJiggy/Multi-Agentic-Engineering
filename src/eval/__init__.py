"""Evaluation framework for the Multi-Agent Engineering System.

Provides pipeline orchestration, metric scoring, benchmark suites,
regression detection, and result reporting.
"""

from src.eval.pipeline import EvalPipeline, PipelineConfig, PipelineResult
from src.eval.metrics.relevance import RelevanceMetric
from src.eval.metrics.accuracy import AccuracyMetric
from src.eval.metrics.safety import SafetyMetric
from src.eval.metrics.latency import LatencyMetric
from src.eval.benchmarks.prompts import PromptBenchmark
from src.eval.benchmarks.agents import AgentBenchmark
from src.eval.benchmarks.tools import ToolBenchmark
from src.eval.regression import RegressionDetector, RegressionResult
from src.eval.reporter import EvalReporter, ReportConfig

__all__ = [
    "EvalPipeline",
    "PipelineConfig",
    "PipelineResult",
    "RelevanceMetric",
    "AccuracyMetric",
    "SafetyMetric",
    "LatencyMetric",
    "PromptBenchmark",
    "AgentBenchmark",
    "ToolBenchmark",
    "RegressionDetector",
    "RegressionResult",
    "EvalReporter",
    "ReportConfig",
]
