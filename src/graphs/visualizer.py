"""Graph visualization for the Multi-Agent Engineering System.

Provides Mermaid/text rendering, execution trace overlay, performance
heatmap generation, and multiple output formats for graph visualization.
"""

from __future__ import annotations

import html
import json
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class RenderFormat(Enum):
    """Output formats for graph visualization."""

    MERMAID = "mermaid"
    TEXT = "text"
    JSON = "json"
    HTML = "html"
    DOT = "dot"


class NodeStyle(Enum):
    """Visual styles for nodes."""

    DEFAULT = "default"
    HIGHLIGHTED = "highlighted"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ENTRY = "entry"
    EXIT = "exit"


@dataclass
class NodeVisualConfig:
    """Visual configuration for a single node."""

    node_id: str
    style: NodeStyle = NodeStyle.DEFAULT
    label: Optional[str] = None
    color: Optional[str] = None
    shape: str = "rectangle"
    tooltip: Optional[str] = None
    icon: Optional[str] = None

    def to_mermaid_shape(self, label: str) -> str:
        """Convert to Mermaid shape syntax."""
        if self.shape == "diamond":
            return f"{{{{{label}}}}}"
        elif self.shape == "rounded":
            return f"({label})"
        elif self.shape == "stadium":
            return f"([{label}])"
        elif self.shape == "circle":
            return f"(({label}))"
        elif self.shape == "cylinder":
            return f"[({label})]"
        elif self.shape == "hexagon":
            return f"{{{{{label}}}}}"
        elif self.shape == "parallelogram":
            return f"/[{label}/]"
        else:
            return f"[{label}]"


@dataclass
class EdgeVisualConfig:
    """Visual configuration for a single edge."""

    source: str
    target: str
    label: Optional[str] = None
    style: str = "solid"
    color: Optional[str] = None
    thickness: int = 1
    dashed: bool = False


@dataclass
class ExecutionTrace:
    """Execution trace data for overlay on the graph."""

    execution_order: List[str] = field(default_factory=list)
    node_durations: Dict[str, float] = field(default_factory=dict)
    node_statuses: Dict[str, str] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)
    retries: Dict[str, int] = field(default_factory=dict)
    total_duration_ms: float = 0.0


@dataclass
class PerformanceData:
    """Performance metrics for heatmap visualization."""

    node_avg_duration: Dict[str, float] = field(default_factory=dict)
    node_call_count: Dict[str, int] = field(default_factory=dict)
    node_error_rate: Dict[str, float] = field(default_factory=dict)
    edge_flow_count: Dict[str, int] = field(default_factory=dict)

    def get_heatmap_value(self, node_id: str, metric: str = "duration") -> float:
        """Get the normalized heatmap value for a node."""
        if metric == "duration":
            vals = list(self.node_avg_duration.values())
            if not vals:
                return 0.0
            max_val = max(vals) if vals else 1.0
            return self.node_avg_duration.get(node_id, 0.0) / max_val if max_val > 0 else 0.0
        elif metric == "errors":
            return self.node_error_rate.get(node_id, 0.0)
        elif metric == "calls":
            vals = list(self.node_call_count.values())
            if not vals:
                return 0.0
            max_val = max(vals) if vals else 1.0
            return self.node_call_count.get(node_id, 0.0) / max_val if max_val > 0 else 0.0
        return 0.0


class GraphVisualizer:
    """Visualizes graph structures in multiple formats.

    Supports:
        - Mermaid diagram rendering
        - ASCII text rendering
        - JSON structure export
        - HTML interactive visualization
        - Graphviz DOT format
        - Execution trace overlay
        - Performance heatmap coloring

    Example:
        >>> viz = GraphVisualizer(graph_data)
        >>> print(viz.render_mermaid())
        >>> print(viz.render_text())
    """

    _STATUS_STYLES = {
        "pending": NodeStyle.DEFAULT,
        "running": NodeStyle.RUNNING,
        "completed": NodeStyle.COMPLETED,
        "failed": NodeStyle.FAILED,
        "skipped": NodeStyle.SKIPPED,
    }

    _MERMAID_COLORS = {
        NodeStyle.DEFAULT: "#4a90d9",
        NodeStyle.HIGHLIGHTED: "#f5a623",
        NodeStyle.RUNNING: "#7ed321",
        NodeStyle.COMPLETED: "#50e3c2",
        NodeStyle.FAILED: "#d0021b",
        NodeStyle.SKIPPED: "#9b9b9b",
        NodeStyle.ENTRY: "#bd10e0",
        NodeStyle.EXIT: "#50e3c2",
    }

    def __init__(
        self,
        graph_data: Dict[str, Any],
        *,
        title: Optional[str] = None,
        direction: str = "TD",
    ) -> None:
        self._graph_data = graph_data
        self._title = title or graph_data.get("name", "Graph")
        self._direction = direction
        self._node_configs: Dict[str, NodeVisualConfig] = {}
        self._edge_configs: List[EdgeVisualConfig] = []
        self._trace: Optional[ExecutionTrace] = None
        self._performance: Optional[PerformanceData] = None
        self._custom_labels: Dict[str, str] = {}

    @property
    def title(self) -> str:
        """Return the graph title."""
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        """Set the graph title."""
        self._title = value

    @property
    def direction(self) -> str:
        """Return the rendering direction."""
        return self._direction

    @direction.setter
    def direction(self, value: str) -> None:
        """Set the rendering direction (TD, LR, BT, RL)."""
        self._direction = value

    def set_node_config(self, node_id: str, config: NodeVisualConfig) -> None:
        """Set visual configuration for a node."""
        self._node_configs[node_id] = config

    def set_edge_config(self, config: EdgeVisualConfig) -> None:
        """Add visual configuration for an edge."""
        self._edge_configs.append(config)

    def set_label(self, node_id: str, label: str) -> None:
        """Set a custom label for a node."""
        self._custom_labels[node_id] = label

    def apply_trace(self, trace: ExecutionTrace) -> None:
        """Apply execution trace data for overlay visualization."""
        self._trace = trace
        for node_id, status in trace.node_statuses.items():
            style = self._STATUS_STYLES.get(status, NodeStyle.DEFAULT)
            if node_id in self._node_configs:
                self._node_configs[node_id].style = style
            else:
                self._node_configs[node_id] = NodeVisualConfig(
                    node_id=node_id, style=style
                )

    def apply_performance(self, perf: PerformanceData) -> None:
        """Apply performance data for heatmap visualization."""
        self._performance = perf

    def clear_overlays(self) -> None:
        """Remove all trace and performance overlays."""
        self._trace = None
        self._performance = None
        self._node_configs.clear()
        self._edge_configs.clear()
        self._custom_labels.clear()

    def _get_nodes(self) -> Dict[str, Dict[str, Any]]:
        """Extract nodes from graph data."""
        return self._graph_data.get("nodes", {})

    def _get_edges(self) -> List[Dict[str, str]]:
        """Extract edges from graph data."""
        raw = self._graph_data.get("edges", [])
        edges: List[Dict[str, str]] = []
        for e in raw:
            if isinstance(e, dict):
                edges.append(e)
            elif isinstance(e, str) and "->" in e:
                parts = e.split("->", 1)
                edges.append({"source": parts[0].strip(), "target": parts[1].strip()})
        return edges

    def _get_node_label(self, node_id: str, node_data: Dict[str, Any]) -> str:
        """Get the display label for a node."""
        if node_id in self._custom_labels:
            return self._custom_labels[node_id]
        config = self._node_configs.get(node_id)
        if config and config.label:
            return config.label
        label = node_data.get("label", node_data.get("name", node_id))
        return str(label)

    def _get_node_type(self, node_id: str, node_data: Dict[str, Any]) -> str:
        """Get the node type for icon/shape selection."""
        return node_data.get("type", node_data.get("node_type", "generic"))

    def render_mermaid(self) -> str:
        """Render the graph as a Mermaid diagram.

        Returns:
            Mermaid diagram string.
        """
        lines: List[str] = [f"graph {self._direction}"]
        nodes = self._get_nodes()
        edges = self._get_edges()

        for node_id, node_data in nodes.items():
            label = self._get_node_label(node_id, node_data)
            config = self._node_configs.get(node_id, NodeVisualConfig(node_id=node_id))
            escaped_label = label.replace('"', "'")
            shape_str = config.to_mermaid_shape(escaped_label)
            style_line = ""
            color = config.color or self._MERMAID_COLORS.get(config.style)
            if color:
                style_line = f"    style {node_id} fill:{color},stroke:#333,stroke-width:2px"
            lines.append(f"    {node_id}{shape_str}")
            if style_line:
                lines.append(style_line)

        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            edge_config = next(
                (ec for ec in self._edge_configs if ec.source == src and ec.target == tgt),
                None,
            )
            edge_label = ""
            if edge_config and edge_config.label:
                edge_label = f"|{edge_config.label}|"
            elif edge.get("label"):
                edge_label = f"|{edge['label']}|"
            elif edge.get("condition"):
                edge_label = f"|{edge['condition']}|"
            arrow = "-->"
            if edge_config:
                if edge_config.dashed:
                    arrow = "-.-"
                if edge_config.thickness > 1:
                    arrow = "==>"
            lines.append(f"    {src} {arrow}{edge_label} {tgt}")

        if self._title:
            lines.insert(0, f"%% {self._title}")

        return "\n".join(lines)

    def render_text(self) -> str:
        """Render the graph as formatted ASCII text.

        Returns:
            ASCII art representation of the graph.
        """
        nodes = self._get_nodes()
        edges = self._get_edges()
        lines: List[str] = []

        if self._title:
            lines.append(f"{'=' * 60}")
            lines.append(f"  {self._title}")
            lines.append(f"{'=' * 60}")
            lines.append("")

        adjacency: Dict[str, List[str]] = defaultdict(list)
        in_degree: Dict[str, int] = {nid: 0 for nid in nodes}
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in nodes and tgt in nodes:
                adjacency[src].append(tgt)
                in_degree[tgt] = in_degree.get(tgt, 0) + 1

        in_deg = dict(in_degree)
        levels: List[List[str]] = []
        remaining = set(nodes.keys())
        while remaining:
            level = sorted(nid for nid in remaining if in_deg.get(nid, 0) == 0)
            if not level:
                level = sorted(remaining)
            levels.append(level)
            for nid in level:
                remaining.discard(nid)
                for neighbor in adjacency.get(nid, []):
                    if neighbor in in_deg:
                        in_deg[neighbor] -= 1

        max_label_len = 0
        for node_id, node_data in nodes.items():
            label = self._get_node_label(node_id, node_data)
            max_label_len = max(max_label_len, len(label))

        box_width = max_label_len + 4

        for level_idx, level in enumerate(levels):
            lines.append(f"  Level {level_idx}:")
            for node_id in level:
                node_data = nodes.get(node_id, {})
                label = self._get_node_label(node_id, node_data)
                config = self._node_configs.get(node_id)
                status = ""
                if config:
                    status = f" [{config.style.value}]"
                elif self._trace and node_id in self._trace.node_statuses:
                    status = f" [{self._trace.node_statuses[node_id]}]"

                duration_str = ""
                if self._trace and node_id in self._trace.node_durations:
                    duration_str = f" ({self._trace.node_durations[node_id]:.1f}ms)"

                line = f"    +{'-' * (box_width - 2)}+"
                lines.append(line)
                content = f"| {label}{status}{duration_str}"
                content = content.ljust(box_width - 1) + "|"
                lines.append(content)
            lines.append(f"    +{'-' * (box_width - 2)}+")

            if level_idx < len(levels) - 1:
                next_level = levels[level_idx + 1]
                for src in level:
                    for tgt in adjacency.get(src, []):
                        if tgt in next_level:
                            lines.append(f"        |")
                            lines.append(f"        v")

            lines.append("")

        if self._trace and self._trace.execution_order:
            lines.append("  Execution Order:")
            for idx, node_id in enumerate(self._trace.execution_order, 1):
                dur = self._trace.node_durations.get(node_id, 0)
                status = self._trace.node_statuses.get(node_id, "unknown")
                lines.append(f"    {idx}. {node_id} [{status}] ({dur:.1f}ms)")
            lines.append("")

        return "\n".join(lines)

    def render_json(self) -> str:
        """Render the graph as a JSON visualization structure.

        Returns:
            JSON string with complete graph layout data.
        """
        nodes = self._get_nodes()
        edges = self._get_edges()

        viz_nodes = []
        for node_id, node_data in nodes.items():
            config = self._node_configs.get(node_id, NodeVisualConfig(node_id=node_id))
            viz_node: Dict[str, Any] = {
                "id": node_id,
                "label": self._get_node_label(node_id, node_data),
                "type": self._get_node_type(node_id, node_data),
                "style": config.style.value,
                "shape": config.shape,
            }
            if config.color:
                viz_node["color"] = config.color
            if self._trace:
                viz_node["trace"] = {
                    "status": self._trace.node_statuses.get(node_id, "pending"),
                    "duration_ms": self._trace.node_durations.get(node_id, 0),
                    "error": self._trace.errors.get(node_id),
                    "retries": self._trace.retries.get(node_id, 0),
                }
            if self._performance:
                viz_node["performance"] = {
                    "avg_duration": self._performance.node_avg_duration.get(node_id, 0),
                    "call_count": self._performance.node_call_count.get(node_id, 0),
                    "error_rate": self._performance.node_error_rate.get(node_id, 0),
                }
            viz_nodes.append(viz_node)

        viz_edges = []
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            viz_edge: Dict[str, Any] = {
                "source": src,
                "target": tgt,
            }
            if edge.get("label"):
                viz_edge["label"] = edge["label"]
            if edge.get("condition"):
                viz_edge["condition"] = edge["condition"]
            edge_config = next(
                (ec for ec in self._edge_configs if ec.source == src and ec.target == tgt),
                None,
            )
            if edge_config:
                viz_edge["style"] = edge_config.style
                viz_edge["dashed"] = edge_config.dashed
                if edge_config.color:
                    viz_edge["color"] = edge_config.color
            flow_key = f"{src}->{tgt}"
            if self._performance:
                viz_edge["flow_count"] = self._performance.edge_flow_count.get(flow_key, 0)
            viz_edges.append(viz_edge)

        result: Dict[str, Any] = {
            "title": self._title,
            "direction": self._direction,
            "nodes": viz_nodes,
            "edges": viz_edges,
        }
        if self._trace:
            result["trace_summary"] = {
                "total_duration_ms": self._trace.total_duration_ms,
                "nodes_executed": len(self._trace.execution_order),
                "errors": len(self._trace.errors),
            }
        return json.dumps(result, indent=2, ensure_ascii=False)

    def render_html(self) -> str:
        """Render the graph as an HTML page.

        Returns:
            Complete HTML string with inline CSS and SVG.
        """
        nodes = self._get_nodes()
        edges = self._get_edges()
        node_count = len(nodes)

        node_width = 140
        node_height = 50
        h_spacing = 180
        v_spacing = 100

        adjacency: Dict[str, List[str]] = defaultdict(list)
        in_degree: Dict[str, int] = {nid: 0 for nid in nodes}
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in nodes and tgt in nodes:
                adjacency[src].append(tgt)
                in_degree[tgt] = in_degree.get(tgt, 0) + 1

        in_deg = dict(in_degree)
        levels: List[List[str]] = []
        remaining = set(nodes.keys())
        while remaining:
            level = sorted(nid for nid in remaining if in_deg.get(nid, 0) == 0)
            if not level:
                level = sorted(remaining)
            levels.append(level)
            for nid in level:
                remaining.discard(nid)
                for neighbor in adjacency.get(nid, []):
                    if neighbor in in_deg:
                        in_deg[neighbor] -= 1

        positions: Dict[str, Tuple[int, int]] = {}
        for level_idx, level in enumerate(levels):
            start_x = -(len(level) - 1) * h_spacing // 2
            for i, nid in enumerate(level):
                x = start_x + i * h_spacing
                y = level_idx * v_spacing
                positions[nid] = (x, y)

        svg_width = max(h_spacing * (max(len(l) for l in levels) + 1), 600)
        svg_height = v_spacing * (len(levels) + 1) + 100

        svg_elements: List[str] = []
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in positions and tgt in positions:
                sx, sy = positions[src]
                tx, ty = positions[tgt]
                sx_abs = sx + svg_width // 2
                sy_abs = sy + 80
                tx_abs = tx + svg_width // 2
                ty_abs = ty + 80
                stroke_color = "#666"
                edge_config = next(
                    (ec for ec in self._edge_configs if ec.source == src and ec.target == tgt),
                    None,
                )
                if edge_config and edge_config.color:
                    stroke_color = edge_config.color
                dash = ' stroke-dasharray="5,5"' if edge_config and edge_config.dashed else ""
                svg_elements.append(
                    f'<line x1="{sx_abs}" y1="{sy_abs + node_height // 2}" '
                    f'x2="{tx_abs}" y2="{ty_abs - node_height // 2}" '
                    f'stroke="{stroke_color}" stroke-width="2"{dash}/>'
                )

        for node_id, node_data in nodes.items():
            if node_id not in positions:
                continue
            x, y = positions[node_id]
            x_abs = x + svg_width // 2 - node_width // 2
            y_abs = y + 80
            label = self._get_node_label(node_id, node_data)
            config = self._node_configs.get(node_id, NodeVisualConfig(node_id=node_id))
            fill = self._MERMAID_COLORS.get(config.style, "#4a90d9")
            svg_elements.append(
                f'<rect x="{x_abs}" y="{y_abs}" width="{node_width}" height="{node_height}" '
                f'rx="8" fill="{fill}" stroke="#333" stroke-width="2"/>'
            )
            escaped_label = html.escape(label)
            svg_elements.append(
                f'<text x="{x_abs + node_width // 2}" y="{y_abs + node_height // 2 + 5}" '
                f'text-anchor="middle" fill="white" font-size="12" font-family="Arial">'
                f'{escaped_label}</text>'
            )

        svg_content = "\n".join(svg_elements)

        trace_html = ""
        if self._trace and self._trace.execution_order:
            rows = ""
            for idx, node_id in enumerate(self._trace.execution_order, 1):
                status = self._trace.node_statuses.get(node_id, "pending")
                dur = self._trace.node_durations.get(node_id, 0)
                error = self._trace.errors.get(node_id, "")
                rows += f"<tr><td>{idx}</td><td>{node_id}</td><td>{status}</td>"
                rows += f"<td>{dur:.1f}ms</td><td>{error}</td></tr>\n"
            trace_html = f"""
            <h3>Execution Trace</h3>
            <table border="1" cellpadding="4" cellspacing="0">
            <tr><th>#</th><th>Node</th><th>Status</th><th>Duration</th><th>Error</th></tr>
            {rows}
            </table>"""

        return f"""<!DOCTYPE html>
<html>
<head>
    <title>{html.escape(self._title)}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
        h1 {{ color: #333; }}
        .graph-container {{ background: white; padding: 20px; border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        svg {{ width: 100%; max-width: {svg_width}px; }}
        table {{ border-collapse: collapse; margin-top: 10px; }}
        th, td {{ padding: 6px 12px; text-align: left; }}
        th {{ background: #4a90d9; color: white; }}
    </style>
</head>
<body>
    <h1>{html.escape(self._title)}</h1>
    <div class="graph-container">
        <svg viewBox="0 0 {svg_width} {svg_height}" xmlns="http://www.w3.org/2000/svg">
            {svg_content}
        </svg>
    </div>
    {trace_html}
</body>
</html>"""

    def render_dot(self) -> str:
        """Render the graph as Graphviz DOT format.

        Returns:
            DOT language string.
        """
        nodes = self._get_nodes()
        edges = self._get_edges()
        lines: List[str] = [
            f'digraph "{self._title}" {{',
            '    rankdir=TB;',
            '    node [shape=box, style=filled, fontname="Arial"];',
            '',
        ]

        for node_id, node_data in nodes.items():
            label = self._get_node_label(node_id, node_data)
            config = self._node_configs.get(node_id, NodeVisualConfig(node_id=node_id))
            fillcolor = self._MERMAID_COLORS.get(config.style, "#4a90d9")
            escaped_label = label.replace('"', '\\"')
            lines.append(
                f'    {node_id} [label="{escaped_label}", fillcolor="{fillcolor}", '
                f'fontcolor="white"];'
            )

        lines.append("")
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            attrs: List[str] = []
            if edge.get("label"):
                attrs.append(f'label="{edge["label"]}"')
            edge_config = next(
                (ec for ec in self._edge_configs if ec.source == src and ec.target == tgt),
                None,
            )
            if edge_config and edge_config.dashed:
                attrs.append("style=dashed")
            attr_str = f" [{', '.join(attrs)}]" if attrs else ""
            lines.append(f"    {src} -> {tgt}{attr_str};")

        lines.append("}")
        return "\n".join(lines)

    def render(self, fmt: RenderFormat = RenderFormat.MERMAID) -> str:
        """Render the graph in the specified format.

        Args:
            fmt: The output format.

        Returns:
            The rendered string.
        """
        if fmt == RenderFormat.MERMAID:
            return self.render_mermaid()
        elif fmt == RenderFormat.TEXT:
            return self.render_text()
        elif fmt == RenderFormat.JSON:
            return self.render_json()
        elif fmt == RenderFormat.HTML:
            return self.render_html()
        elif fmt == RenderFormat.DOT:
            return self.render_dot()
        raise ValueError(f"Unsupported format: {fmt}")

    def render_performance_heatmap(
        self, metric: str = "duration"
    ) -> str:
        """Render a performance heatmap overlay on the graph.

        Args:
            metric: The metric to visualize ('duration', 'errors', 'calls').

        Returns:
            Mermaid diagram with performance-based coloring.
        """
        if self._performance is None:
            return self.render_mermaid()

        nodes = self._get_nodes()
        for node_id in nodes:
            value = self._performance.get_heatmap_value(node_id, metric)
            r = int(255 * value)
            g = int(255 * (1 - value))
            color = f"#{r:02x}{g:02x}40"
            self._node_configs[node_id] = NodeVisualConfig(
                node_id=node_id, color=color, style=NodeStyle.HIGHLIGHTED
            )

        result = self.render_mermaid()
        self._performance = None
        return result

    @classmethod
    def from_graph_engine(cls, engine: Any, **kwargs: Any) -> "GraphVisualizer":
        """Create a visualizer from a GraphEngine instance.

        Args:
            engine: A GraphEngine with nodes and edges.
            **kwargs: Additional arguments for the visualizer.

        Returns:
            A configured GraphVisualizer.
        """
        graph_data = engine.to_dict()
        return cls(graph_data, **kwargs)
