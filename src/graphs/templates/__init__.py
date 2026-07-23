"""Graph template patterns for the Multi-Agent Engineering System."""

from .pipeline import LinearPipeline, PipelineStep, PipelineConfig, PipelineResult
from .map_reduce import MapReduceGraph, MapReduceConfig, MapReduceResult, MapTaskResult
from .supervisor import SupervisorGraph, SupervisorConfig, SupervisorResult, WorkerConfig, WorkerStatus

__all__ = [
    "LinearPipeline",
    "PipelineStep",
    "PipelineConfig",
    "PipelineResult",
    "MapReduceGraph",
    "MapReduceConfig",
    "MapReduceResult",
    "MapTaskResult",
    "SupervisorGraph",
    "SupervisorConfig",
    "SupervisorResult",
    "WorkerConfig",
    "WorkerStatus",
]
