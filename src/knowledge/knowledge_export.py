"""
Knowledge Export Module

Provides export capabilities for multiple formats (JSON, RDF, CSV, Markdown),
knowledge visualization, and report generation.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import KnowledgeEntry, KnowledgeType, KnowledgeRelation

logger = logging.getLogger(__name__)


class ExportFormat(Enum):
    """Supported export formats."""
    JSON = "json"
    JSON_LD = "json_ld"
    RDF_XML = "rdf_xml"
    TURTLE = "turtle"
    CSV = "csv"
    MARKDOWN = "markdown"
    HTML = "html"
    YAML = "yaml"
    GRAPHML = "graphml"


class VisualizationType(Enum):
    """Types of knowledge visualization."""
    GRAPH = "graph"
    TREE = "tree"
    TABLE = "table"
    MIND_MAP = "mind_map"
    TIMELINE = "timeline"
    CLUSTER = "cluster"
    HIERARCHY = "hierarchy"


@dataclass
class ExportConfig:
    """Configuration for knowledge export."""
    format: ExportFormat = ExportFormat.JSON
    include_metadata: bool = True
    include_relations: bool = True
    include_confidence: bool = True
    pretty_print: bool = True
    encoding: str = "utf-8"
    max_depth: Optional[int] = None
    filter_types: Optional[List[KnowledgeType]] = None
    filter_min_confidence: float = 0.0
    custom_fields: List[str] = field(default_factory=list)
    namespace_uri: Optional[str] = None


@dataclass
class ExportResult:
    """Result of an export operation."""
    format: ExportFormat
    data: str
    entry_count: int
    metadata: Dict[str, Any]
    timestamp: datetime = field(default_factory=datetime.now)
    filename: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "format": self.format.value,
            "entry_count": self.entry_count,
            "metadata": self.metadata,
            "timestamp": self.timestamp.isoformat(),
            "filename": self.filename,
            "data_size": len(self.data)
        }

    def save(self, filepath: str) -> None:
        """Save export to file."""
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(self.data)
        logger.info("Exported to %s", filepath)


@dataclass
class VisualizationConfig:
    """Configuration for knowledge visualization."""
    viz_type: VisualizationType = VisualizationType.GRAPH
    width: int = 1200
    height: int = 800
    show_labels: bool = True
    show_confidence: bool = True
    color_by_type: bool = True
    layout: str = "force_directed"
    node_size_attribute: str = "confidence"
    edge_width_attribute: str = "weight"
    title: Optional[str] = None


@dataclass
class ReportConfig:
    """Configuration for knowledge reports."""
    title: str = "Knowledge Report"
    author: str = "Knowledge System"
    include_summary: bool = True
    include_statistics: bool = True
    include_full_entries: bool = False
    include_relations: bool = True
    include_charts: bool = True
    date_format: str = "%Y-%m-%d"
    language: str = "en"


@dataclass
class ReportSection:
    """A section in a knowledge report."""
    title: str
    content: str
    subsections: List['ReportSection'] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class KnowledgeExporter:
    """
    Exports knowledge entries to multiple formats and generates reports.

    Supports JSON, RDF, CSV, Markdown, and other formats with
    visualization and reporting capabilities.
    """

    def __init__(self, config: Optional[ExportConfig] = None):
        """
        Initialize KnowledgeExporter.

        Args:
            config: Export configuration. Uses defaults if not provided.
        """
        self.config = config or ExportConfig()
        self._formatters: Dict[ExportFormat, Callable] = {
            ExportFormat.JSON: self._format_json,
            ExportFormat.JSON_LD: self._format_json_ld,
            ExportFormat.RDF_XML: self._format_rdf_xml,
            ExportFormat.TURTLE: self._format_turtle,
            ExportFormat.CSV: self._format_csv,
            ExportFormat.MARKDOWN: self._format_markdown,
            ExportFormat.HTML: self._format_html,
        }
        self._export_history: List[ExportResult] = []
        logger.info("KnowledgeExporter initialized with format=%s", self.config.format.value)

    def export(
        self,
        entries: List[KnowledgeEntry],
        config: Optional[ExportConfig] = None
    ) -> ExportResult:
        """
        Export knowledge entries to the configured format.

        Args:
            entries: Knowledge entries to export
            config: Export configuration (overrides instance config)

        Returns:
            ExportResult with formatted data
        """
        export_config = config or self.config
        filtered_entries = self._filter_entries(entries, export_config)

        formatter = self._formatters.get(export_config.format)
        if not formatter:
            raise ValueError(f"Unsupported format: {export_config.format}")

        data = formatter(filtered_entries, export_config)

        result = ExportResult(
            format=export_config.format,
            data=data,
            entry_count=len(filtered_entries),
            metadata={
                "total_entries": len(entries),
                "filtered_count": len(filtered_entries),
                "config": {
                    "include_metadata": export_config.include_metadata,
                    "include_relations": export_config.include_relations,
                    "include_confidence": export_config.include_confidence
                }
            }
        )

        self._export_history.append(result)
        logger.info(
            "Exported %d entries to %s",
            len(filtered_entries), export_config.format.value
        )

        return result

    def export_to_file(
        self,
        entries: List[KnowledgeEntry],
        filepath: str,
        config: Optional[ExportConfig] = None
    ) -> ExportResult:
        """
        Export knowledge entries to a file.

        Args:
            entries: Knowledge entries to export
            filepath: Output file path
            config: Export configuration

        Returns:
            ExportResult with file information
        """
        result = self.export(entries, config)
        result.filename = filepath
        result.save(filepath)
        return result

    def _filter_entries(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> List[KnowledgeEntry]:
        """Filter entries based on configuration."""
        filtered = entries

        if config.filter_types:
            filtered = [
                e for e in filtered if e.type in config.filter_types
            ]

        if config.filter_min_confidence > 0:
            filtered = [
                e for e in filtered if e.confidence >= config.filter_min_confidence
            ]

        return filtered

    def _format_json(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as JSON."""
        data = []
        for entry in entries:
            entry_dict = {
                "id": entry.id,
                "name": entry.name,
                "type": entry.type.value,
                "content": entry.content
            }

            if config.include_confidence:
                entry_dict["confidence"] = entry.confidence

            if config.include_metadata:
                entry_dict["metadata"] = entry.metadata

            if config.include_relations:
                entry_dict["relations"] = [
                    {
                        "source_id": r.source_id,
                        "target_id": r.target_id,
                        "relation_type": r.relation_type,
                        "weight": r.weight
                    }
                    for r in entry.relations
                ]

            entry_dict["created_at"] = entry.created_at.isoformat()
            entry_dict["updated_at"] = entry.updated_at.isoformat()

            data.append(entry_dict)

        if config.pretty_print:
            return json.dumps(data, indent=2, ensure_ascii=False)
        return json.dumps(data, ensure_ascii=False)

    def _format_json_ld(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as JSON-LD."""
        namespace = config.namespace_uri or "http://example.org/knowledge/"

        context = {
            "@context": {
                "name": "http://schema.org/name",
                "description": "http://schema.org/description",
                "type": "@type",
                "confidence": f"{namespace}confidence",
                "KnowledgeEntry": f"{namespace}KnowledgeEntry",
                "KnowledgeConcept": f"{namespace}KnowledgeConcept",
                "KnowledgeFact": f"{namespace}KnowledgeFact",
                "KnowledgeEntity": f"{namespace}KnowledgeEntity"
            }
        }

        data = [context]
        for entry in entries:
            type_map = {
                KnowledgeType.CONCEPT: "KnowledgeConcept",
                KnowledgeType.FACT: "KnowledgeFact",
                KnowledgeType.ENTITY: "KnowledgeEntity",
                KnowledgeType.PROCEDURE: "KnowledgeProcedure",
                KnowledgeType.RULE: "KnowledgeRule",
                KnowledgeType.PATTERN: "KnowledgePattern",
                KnowledgeType.EVENT: "KnowledgeEvent",
                KnowledgeType.RELATION: "KnowledgeRelation"
            }

            entry_dict = {
                "@type": type_map.get(entry.type, "KnowledgeEntry"),
                "@id": f"{namespace}{entry.id}",
                "name": entry.name,
                "description": entry.content,
                "confidence": entry.confidence
            }

            if config.include_metadata:
                entry_dict[f"{namespace}metadata"] = entry.metadata

            data.append(entry_dict)

        return json.dumps(data, indent=2, ensure_ascii=False)

    def _format_rdf_xml(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as RDF/XML."""
        namespace = config.namespace_uri or "http://example.org/knowledge/"

        xml_parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"',
            f'         xmlns:kb="{namespace}">',
            ''
        ]

        for entry in entries:
            xml_parts.append(f'  <kb:KnowledgeEntry rdf:about="{namespace}{entry.id}">')
            xml_parts.append(f'    <kb:name>{self._xml_escape(entry.name)}</kb:name>')
            xml_parts.append(f'    <kb:content>{self._xml_escape(entry.content)}</kb:content>')
            xml_parts.append(f'    <kb:type>{entry.type.value}</kb:type>')
            xml_parts.append(f'    <kb:confidence rdf:datatype="http://www.w3.org/2001/XMLSchema#float">{entry.confidence}</kb:confidence>')

            if config.include_metadata:
                for key, value in entry.metadata.items():
                    xml_parts.append(f'    <kb:{key}>{self._xml_escape(str(value))}</kb:{key}>')

            if config.include_relations:
                for relation in entry.relations:
                    xml_parts.append(f'    <kb:relation>')
                    xml_parts.append(f'      <kb:Relation>')
                    xml_parts.append(f'        <kb:target rdf:resource="{namespace}{relation.target_id}"/>')
                    xml_parts.append(f'        <kb:relationType>{relation.relation_type}</kb:relationType>')
                    xml_parts.append(f'        <kb:weight rdf:datatype="http://www.w3.org/2001/XMLSchema#float">{relation.weight}</kb:weight>')
                    xml_parts.append(f'      </kb:Relation>')
                    xml_parts.append(f'    </kb:relation>')

            xml_parts.append(f'  </kb:KnowledgeEntry>')
            xml_parts.append('')

        xml_parts.append('</rdf:RDF>')
        return '\n'.join(xml_parts)

    def _format_turtle(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as Turtle RDF."""
        namespace = config.namespace_uri or "http://example.org/knowledge/"

        lines = [
            f"@prefix kb: <{namespace}> .",
            f"@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
            f"@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
            ""
        ]

        for entry in entries:
            lines.append(f'kb:{entry.id} a kb:KnowledgeEntry ;')
            lines.append(f'    kb:name "{entry.name}" ;')
            lines.append(f'    kb:content "{entry.content[:100]}..." ;')
            lines.append(f'    kb:type "{entry.type.value}" ;')
            lines.append(f'    kb:confidence "{entry.confidence}"^^xsd:float ;')
            lines.append(f'    kb:created "{entry.created_at.isoformat()}"^^xsd:dateTime .')
            lines.append('')

            if config.include_relations:
                for relation in entry.relations:
                    lines.append(f'kb:{entry.id} kb:relationTo kb:{relation.target_id} .')

            lines.append('')

        return '\n'.join(lines)

    def _format_csv(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as CSV."""
        output = io.StringIO()

        fieldnames = ['id', 'name', 'type', 'content', 'confidence', 'created_at', 'updated_at']

        if config.include_metadata:
            all_metadata_keys = set()
            for entry in entries:
                all_metadata_keys.update(entry.metadata.keys())
            fieldnames.extend(sorted(all_metadata_keys))

        if config.include_relations:
            fieldnames.append('relation_count')
            fieldnames.append('relation_targets')

        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()

        for entry in entries:
            row = {
                'id': entry.id,
                'name': entry.name,
                'type': entry.type.value,
                'content': entry.content,
                'confidence': entry.confidence,
                'created_at': entry.created_at.isoformat(),
                'updated_at': entry.updated_at.isoformat()
            }

            if config.include_metadata:
                for key in all_metadata_keys:
                    row[key] = entry.metadata.get(key, '')

            if config.include_relations:
                row['relation_count'] = len(entry.relations)
                row['relation_targets'] = ';'.join(
                    r.target_id for r in entry.relations
                )

            writer.writerow(row)

        return output.getvalue()

    def _format_markdown(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as Markdown."""
        lines = [
            "# Knowledge Export",
            f"*Exported on {datetime.now().strftime(config.date_format if hasattr(config, 'date_format') else '%Y-%m-%d')}*",
            f"*Total entries: {len(entries)}*",
            ""
        ]

        by_type: Dict[KnowledgeType, List[KnowledgeEntry]] = defaultdict(list)
        for entry in entries:
            by_type[entry.type].append(entry)

        for ktype, type_entries in by_type.items():
            lines.append(f"## {ktype.value.capitalize()}s ({len(type_entries)})")
            lines.append("")

            for entry in type_entries:
                lines.append(f"### {entry.name}")
                lines.append(f"- **ID:** `{entry.id}`")
                lines.append(f"- **Type:** {entry.type.value}")

                if config.include_confidence:
                    lines.append(f"- **Confidence:** {entry.confidence:.2f}")

                lines.append(f"- **Created:** {entry.created_at.strftime('%Y-%m-%d')}")
                lines.append(f"- **Updated:** {entry.updated_at.strftime('%Y-%m-%d')}")
                lines.append("")
                lines.append(f"{entry.content}")
                lines.append("")

                if config.include_relations and entry.relations:
                    lines.append("**Relations:**")
                    for relation in entry.relations:
                        lines.append(f"- {relation.relation_type} -> `{relation.target_id}` (weight: {relation.weight:.2f})")
                    lines.append("")

                if config.include_metadata and entry.metadata:
                    lines.append("<details>")
                    lines.append("<summary>Metadata</summary>")
                    lines.append("")
                    lines.append("```json")
                    lines.append(json.dumps(entry.metadata, indent=2))
                    lines.append("```")
                    lines.append("</details>")
                    lines.append("")

                lines.append("---")
                lines.append("")

        return '\n'.join(lines)

    def _format_html(
        self,
        entries: List[KnowledgeEntry],
        config: ExportConfig
    ) -> str:
        """Format entries as HTML."""
        html_parts = [
            '<!DOCTYPE html>',
            '<html lang="en">',
            '<head>',
            '    <meta charset="UTF-8">',
            '    <meta name="viewport" content="width=device-width, initial-scale=1.0">',
            '    <title>Knowledge Export</title>',
            '    <style>',
            '        body { font-family: Arial, sans-serif; margin: 20px; }',
            '        .entry { border: 1px solid #ccc; padding: 15px; margin: 10px 0; border-radius: 5px; }',
            '        .entry-header { display: flex; justify-content: space-between; margin-bottom: 10px; }',
            '        .entry-type { background: #e0e0e0; padding: 2px 8px; border-radius: 3px; }',
            '        .confidence { color: #666; }',
            '        .relations { margin-top: 10px; padding: 10px; background: #f5f5f5; }',
            '        .metadata { margin-top: 10px; font-size: 0.9em; color: #666; }',
            '    </style>',
            '</head>',
            '<body>',
            '    <h1>Knowledge Export</h1>',
            f'    <p>Exported on {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>',
            f'    <p>Total entries: {len(entries)}</p>',
            ''
        ]

        for entry in entries:
            html_parts.append('    <div class="entry">')
            html_parts.append(f'        <div class="entry-header">')
            html_parts.append(f'            <h2>{entry.name}</h2>')
            html_parts.append(f'            <span class="entry-type">{entry.type.value}</span>')
            html_parts.append(f'        </div>')
            html_parts.append(f'        <p><strong>ID:</strong> <code>{entry.id}</code></p>')

            if config.include_confidence:
                html_parts.append(f'        <p class="confidence">Confidence: {entry.confidence:.2f}</p>')

            html_parts.append(f'        <p>{entry.content}</p>')

            if config.include_relations and entry.relations:
                html_parts.append('        <div class="relations">')
                html_parts.append('            <strong>Relations:</strong>')
                html_parts.append('            <ul>')
                for relation in entry.relations:
                    html_parts.append(f'                <li>{relation.relation_type} -&gt; {relation.target_id} (weight: {relation.weight:.2f})</li>')
                html_parts.append('            </ul>')
                html_parts.append('        </div>')

            html_parts.append('    </div>')

        html_parts.extend([
            '</body>',
            '</html>'
        ])

        return '\n'.join(html_parts)

    def _xml_escape(self, text: str) -> str:
        """Escape special XML characters."""
        return (text
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;")
                .replace("'", "&apos;"))

    def generate_visualization(
        self,
        entries: List[KnowledgeEntry],
        config: Optional[VisualizationConfig] = None
    ) -> str:
        """
        Generate a visualization of knowledge entries.

        Args:
            entries: Knowledge entries to visualize
            config: Visualization configuration

        Returns:
            HTML string with visualization
        """
        viz_config = config or VisualizationConfig()

        nodes = []
        edges = []
        node_ids = set()

        for entry in entries:
            nodes.append({
                "id": entry.id,
                "label": entry.name[:30],
                "type": entry.type.value,
                "confidence": entry.confidence,
                "size": entry.confidence * 30 + 10
            })
            node_ids.add(entry.id)

            for relation in entry.relations:
                if relation.target_id in node_ids or any(e.id == relation.target_id for e in entries):
                    edges.append({
                        "source": entry.id,
                        "target": relation.target_id,
                        "label": relation.relation_type,
                        "weight": relation.weight
                    })

        type_colors = {
            "concept": "#4CAF50",
            "fact": "#2196F3",
            "procedure": "#FF9800",
            "entity": "#9C27B0",
            "relation": "#F44336",
            "rule": "#00BCD4",
            "pattern": "#795548",
            "event": "#607D8B"
        }

        html = f'''<!DOCTYPE html>
<html>
<head>
    <title>{viz_config.title or "Knowledge Visualization"}</title>
    <style>
        body {{ margin: 0; padding: 0; background: #1a1a2e; }}
        #canvas {{ width: 100vw; height: 100vh; }}
        .legend {{ position: absolute; top: 10px; left: 10px; background: rgba(255,255,255,0.9); padding: 15px; border-radius: 5px; }}
        .legend-item {{ display: flex; align-items: center; margin: 5px 0; }}
        .legend-color {{ width: 15px; height: 15px; margin-right: 8px; border-radius: 3px; }}
    </style>
</head>
<body>
    <div id="canvas"></div>
    <div class="legend">
        <h4>Knowledge Types</h4>
        {"".join(f'<div class="legend-item"><div class="legend-color" style="background:{color}"></div>{type_name}</div>' for type_name, color in type_colors.items())}
    </div>
    <script>
        const nodes = {json.dumps(nodes)};
        const edges = {json.dumps(edges)};
        const typeColors = {json.dumps(type_colors)};
        
        const canvas = document.getElementById('canvas');
        const ctx = canvas.getContext('2d');
        canvas.width = window.innerWidth;
        canvas.height = window.innerHeight;
        
        const nodePositions = {{}};
        nodes.forEach((node, i) => {{
            const angle = (2 * Math.PI * i) / nodes.length;
            const radius = Math.min(canvas.width, canvas.height) * 0.35;
            nodePositions[node.id] = {{
                x: canvas.width / 2 + radius * Math.cos(angle),
                y: canvas.height / 2 + radius * Math.sin(angle)
            }};
        }});
        
        function draw() {{
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            
            edges.forEach(edge => {{
                const source = nodePositions[edge.source];
                const target = nodePositions[edge.target];
                if (source && target) {{
                    ctx.beginPath();
                    ctx.moveTo(source.x, source.y);
                    ctx.lineTo(target.x, target.y);
                    ctx.strokeStyle = 'rgba(255,255,255,0.3)';
                    ctx.lineWidth = edge.weight * 3;
                    ctx.stroke();
                }}
            }});
            
            nodes.forEach(node => {{
                const pos = nodePositions[node.id];
                const color = typeColors[node.type] || '#fff';
                
                ctx.beginPath();
                ctx.arc(pos.x, pos.y, node.size / 2, 0, Math.PI * 2);
                ctx.fillStyle = color;
                ctx.fill();
                ctx.strokeStyle = 'rgba(255,255,255,0.5)';
                ctx.stroke();
                
                ctx.fillStyle = '#fff';
                ctx.font = '12px Arial';
                ctx.textAlign = 'center';
                ctx.fillText(node.label, pos.x, pos.y + node.size / 2 + 15);
            }});
        }}
        
        draw();
    </script>
</body>
</html>'''
        return html

    def generate_report(
        self,
        entries: List[KnowledgeEntry],
        config: Optional[ReportConfig] = None
    ) -> str:
        """
        Generate a Markdown report for knowledge entries.

        Args:
            entries: Knowledge entries to include
            config: Report configuration

        Returns:
            Markdown report string
        """
        report_config = config or ReportConfig()

        sections = []

        if report_config.include_summary:
            sections.append(self._generate_summary_section(entries, report_config))

        if report_config.include_statistics:
            sections.append(self._generate_statistics_section(entries, report_config))

        type_sections = self._generate_type_sections(entries, report_config)
        sections.extend(type_sections)

        if report_config.include_relations:
            sections.append(self._generate_relations_section(entries, report_config))

        report_parts = [
            f"# {report_config.title}",
            "",
            f"*Author: {report_config.author}*",
            f"*Generated: {datetime.now().strftime(report_config.date_format)}*",
            f"*Total Entries: {len(entries)}*",
            "",
            "---",
            ""
        ]

        for section in sections:
            report_parts.append(self._render_section(section, 0))

        return '\n'.join(report_parts)

    def _generate_summary_section(
        self,
        entries: List[KnowledgeEntry],
        config: ReportConfig
    ) -> ReportSection:
        """Generate summary section."""
        type_counts = defaultdict(int)
        for entry in entries:
            type_counts[entry.type.value] += 1

        avg_confidence = (
            sum(e.confidence for e in entries) / len(entries)
            if entries else 0
        )

        content_parts = [
            "This report provides an overview of the knowledge base.",
            "",
            "### Key Metrics",
            f"- **Total Entries:** {len(entries)}",
            f"- **Average Confidence:** {avg_confidence:.2f}",
            f"- **Knowledge Types:** {len(type_counts)}",
            "",
            "### Type Distribution",
        ]

        for ktype, count in sorted(type_counts.items()):
            percentage = (count / len(entries) * 100) if entries else 0
            content_parts.append(f"- **{ktype}:** {count} ({percentage:.1f}%)")

        return ReportSection(
            title="Summary",
            content='\n'.join(content_parts)
        )

    def _generate_statistics_section(
        self,
        entries: List[KnowledgeEntry],
        config: ReportConfig
    ) -> ReportSection:
        """Generate statistics section."""
        if not entries:
            return ReportSection(title="Statistics", content="No entries available.")

        confidences = [e.confidence for e in entries]
        content_parts = [
            "### Confidence Distribution",
            f"- **Min:** {min(confidences):.2f}",
            f"- **Max:** {max(confidences):.2f}",
            f"- **Average:** {sum(confidences) / len(confidences):.2f}",
            f"- **Median:** {sorted(confidences)[len(confidences) // 2]:.2f}",
            "",
            "### Temporal Statistics",
            f"- **Oldest Entry:** {min(e.created_at for e in entries).strftime('%Y-%m-%d')}",
            f"- **Newest Entry:** {max(e.created_at for e in entries).strftime('%Y-%m-%d')}",
            f"- **Total Relations:** {sum(len(e.relations) for e in entries)}"
        ]

        return ReportSection(
            title="Statistics",
            content='\n'.join(content_parts)
        )

    def _generate_type_sections(
        self,
        entries: List[KnowledgeEntry],
        config: ReportConfig
    ) -> List[ReportSection]:
        """Generate sections for each knowledge type."""
        sections = []
        by_type: Dict[KnowledgeType, List[KnowledgeEntry]] = defaultdict(list)

        for entry in entries:
            by_type[entry.type].append(entry)

        for ktype, type_entries in by_type.items():
            content_parts = [
                f"*Count: {len(type_entries)}*",
                ""
            ]

            if config.include_full_entries:
                for entry in type_entries[:20]:
                    content_parts.append(f"#### {entry.name}")
                    content_parts.append(f"- **ID:** `{entry.id}`")
                    content_parts.append(f"- **Confidence:** {entry.confidence:.2f}")
                    content_parts.append(f"- **Content:** {entry.content[:200]}...")
                    content_parts.append("")
            else:
                for entry in type_entries[:10]:
                    content_parts.append(f"- **{entry.name}** (confidence: {entry.confidence:.2f})")

            sections.append(ReportSection(
                title=f"{ktype.value.capitalize()}s",
                content='\n'.join(content_parts)
            ))

        return sections

    def _generate_relations_section(
        self,
        entries: List[KnowledgeEntry],
        config: ReportConfig
    ) -> ReportSection:
        """Generate relations section."""
        all_relations = []
        for entry in entries:
            all_relations.extend(entry.relations)

        relation_types: Dict[str, int] = defaultdict(int)
        for rel in all_relations:
            relation_types[rel.relation_type] += 1

        content_parts = [
            f"### Relation Overview",
            f"- **Total Relations:** {len(all_relations)}",
            f"- **Unique Types:** {len(relation_types)}",
            "",
            "### Relation Type Distribution"
        ]

        for rel_type, count in sorted(relation_types.items(), key=lambda x: -x[1]):
            content_parts.append(f"- **{rel_type}:** {count}")

        return ReportSection(
            title="Relations",
            content='\n'.join(content_parts)
        )

    def _render_section(self, section: ReportSection, depth: int) -> str:
        """Render a report section to Markdown."""
        prefix = '#' * (depth + 2)
        parts = [
            f"{prefix} {section.title}",
            "",
            section.content,
            ""
        ]

        for subsection in section.subsections:
            parts.append(self._render_section(subsection, depth + 1))

        return '\n'.join(parts)

    def get_export_history(self) -> List[ExportResult]:
        """Get history of all export operations."""
        return self._export_history.copy()

    def clear_history(self) -> None:
        """Clear export history."""
        self._export_history.clear()
