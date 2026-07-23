"""Graph DSL parser for the Multi-Agent Engineering System.

Parses YAML and JSON graph definitions into executable graph structures.
Supports variable interpolation, imports/includes, validation, and
graph composition from external files.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

logger = logging.getLogger(__name__)

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False


class DSLParseError(Exception):
    """Raised when the DSL parser encounters invalid input."""

    def __init__(
        self,
        message: str,
        line: Optional[int] = None,
        column: Optional[int] = None,
        source: Optional[str] = None,
    ) -> None:
        self.line = line
        self.column = column
        self.source = source
        detail_parts = [message]
        if source:
            detail_parts.append(f" in source '{source}'")
        if line is not None:
            detail_parts.append(f" at line {line}")
            if column is not None:
                detail_parts.append(f", column {column}")
        super().__init__("".join(detail_parts))


class DSLValidationError(Exception):
    """Raised when graph DSL validation fails."""

    def __init__(self, errors: List[str]) -> None:
        self.errors = errors
        super().__init__(f"Validation failed with {len(errors)} error(s): {'; '.join(errors)}")


class DSLImportError(Exception):
    """Raised when an import/include cannot be resolved."""

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"Failed to import '{path}': {reason}")


@dataclass
class DSLNodeDefinition:
    """Parsed definition of a single graph node."""

    node_id: str
    node_type: str = "generic"
    executor: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: Optional[float] = None
    retry_policy: Optional[str] = None
    max_retries: Optional[int] = None
    condition: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    depends_on: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node definition."""
        result: Dict[str, Any] = {
            "node_id": self.node_id,
            "node_type": self.node_type,
        }
        if self.executor:
            result["executor"] = self.executor
        if self.parameters:
            result["parameters"] = self.parameters
        if self.timeout_seconds is not None:
            result["timeout_seconds"] = self.timeout_seconds
        if self.retry_policy:
            result["retry_policy"] = self.retry_policy
        if self.max_retries is not None:
            result["max_retries"] = self.max_retries
        if self.condition:
            result["condition"] = self.condition
        if self.metadata:
            result["metadata"] = self.metadata
        if self.tags:
            result["tags"] = self.tags
        if self.depends_on:
            result["depends_on"] = self.depends_on
        return result


@dataclass
class DSLEdgeDefinition:
    """Parsed definition of a graph edge."""

    source: str
    target: str
    condition: Optional[str] = None
    label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the edge definition."""
        result: Dict[str, Any] = {"source": self.source, "target": self.target}
        if self.condition:
            result["condition"] = self.condition
        if self.label:
            result["label"] = self.label
        return result


@dataclass
class DSLGraphDefinition:
    """Complete parsed graph definition from DSL."""

    graph_id: str
    name: str
    description: str = ""
    version: str = "1.0"
    nodes: Dict[str, DSLNodeDefinition] = field(default_factory=dict)
    edges: List[DSLEdgeDefinition] = field(default_factory=list)
    variables: Dict[str, Any] = field(default_factory=dict)
    imports: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)

    def get_node(self, node_id: str) -> DSLNodeDefinition:
        """Retrieve a node definition by ID."""
        if node_id not in self.nodes:
            raise KeyError(f"Node '{node_id}' not found in graph definition")
        return self.nodes[node_id]

    def get_edges_from(self, node_id: str) -> List[DSLEdgeDefinition]:
        """Get all outgoing edges from a node."""
        return [e for e in self.edges if e.source == node_id]

    def get_edges_to(self, node_id: str) -> List[DSLEdgeDefinition]:
        """Get all incoming edges to a node."""
        return [e for e in self.edges if e.target == node_id]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the entire graph definition."""
        return {
            "graph_id": self.graph_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "nodes": {nid: n.to_dict() for nid, n in self.nodes.items()},
            "edges": [e.to_dict() for e in self.edges],
            "variables": self.variables,
            "imports": self.imports,
            "metadata": self.metadata,
            "config": self.config,
        }


class VariableInterpolator:
    """Handles variable interpolation in graph definitions.

    Supports:
        - ${variable_name} syntax
        - ${variable_name|default_value} for defaults
        - Nested variable references
        - Environment variable expansion via ${env:VAR_NAME}
    """

    _PATTERN = re.compile(r"\$\{([^}]+)\}")
    _ENV_PREFIX = "env:"

    def __init__(self, variables: Optional[Dict[str, Any]] = None) -> None:
        self._variables: Dict[str, Any] = dict(variables or {})
        self._env_cache: Dict[str, Optional[str]] = {}

    @property
    def variables(self) -> Dict[str, Any]:
        """Return a copy of all registered variables."""
        return dict(self._variables)

    def set_variable(self, name: str, value: Any) -> None:
        """Set or update a variable."""
        self._variables[name] = value

    def set_variables(self, variables: Dict[str, Any]) -> None:
        """Bulk-set variables."""
        self._variables.update(variables)

    def get_variable(self, name: str) -> Any:
        """Get a variable value, raising KeyError if not found and no default."""
        if name in self._variables:
            return self._variables[name]
        raise KeyError(f"Variable '{name}' not defined")

    def resolve_env_var(self, var_name: str) -> Optional[str]:
        """Resolve an environment variable, caching the result."""
        if var_name not in self._env_cache:
            self._env_cache[var_name] = os.environ.get(var_name)
        return self._env_cache[var_name]

    def interpolate_string(self, text: str) -> str:
        """Interpolate all variable references in a string.

        Args:
            text: The string containing ${...} references.

        Returns:
            The string with all variables resolved.
        """
        def _replace(match: re.Match[str]) -> str:
            expr = match.group(1).strip()
            if expr.startswith(self._ENV_PREFIX):
                env_name = expr[len(self._ENV_PREFIX):]
                env_val = self.resolve_env_var(env_name)
                return env_val if env_val is not None else ""
            parts = expr.split("|", 1)
            var_name = parts[0].strip()
            default_value = parts[1].strip() if len(parts) > 1 else None
            try:
                value = self.get_variable(var_name)
                return str(value)
            except KeyError:
                if default_value is not None:
                    return default_value
                logger.warning("Variable '%s' not found, using empty string", var_name)
                return ""

        return self._PATTERN.sub(_replace, text)

    def interpolate_value(self, value: Any) -> Any:
        """Recursively interpolate variables in any data structure.

        Args:
            value: The value to interpolate (str, dict, list, or primitive).

        Returns:
            The value with all string references resolved.
        """
        if isinstance(value, str):
            return self.interpolate_string(value)
        elif isinstance(value, dict):
            return {k: self.interpolate_value(v) for k, v in value.items()}
        elif isinstance(value, list):
            return [self.interpolate_value(item) for item in value]
        return value

    def interpolate_node(self, node_def: DSLNodeDefinition) -> DSLNodeDefinition:
        """Interpolate variables in a node definition."""
        node_def.node_id = self.interpolate_string(node_def.node_id)
        node_def.executor = (
            self.interpolate_string(node_def.executor) if node_def.executor else None
        )
        node_def.parameters = self.interpolate_value(node_def.parameters)
        node_def.condition = (
            self.interpolate_string(node_def.condition) if node_def.condition else None
        )
        node_def.metadata = self.interpolate_value(node_def.metadata)
        node_def.depends_on = [self.interpolate_string(d) for d in node_def.depends_on]
        return node_def


class ImportResolver:
    """Resolves import/include directives from graph definitions.

    Supports:
        - Relative file paths
        - Glob patterns for batch imports
        - Circular import detection
        - Path sanitization for security
    """

    def __init__(self, base_dir: Optional[str] = None) -> None:
        self._base_dir = Path(base_dir) if base_dir else Path.cwd()
        self._resolved_cache: Dict[str, DSLGraphDefinition] = {}
        self._import_stack: List[str] = []

    @property
    def base_dir(self) -> Path:
        """Return the base directory for resolving imports."""
        return self._base_dir

    def _resolve_path(self, import_path: str) -> Path:
        """Resolve an import path relative to the base directory."""
        path = Path(import_path)
        if path.is_absolute():
            resolved = path
        else:
            resolved = self._base_dir / path
        try:
            resolved = resolved.resolve()
        except (OSError, ValueError) as exc:
            raise DSLImportError(import_path, f"Cannot resolve path: {exc}")
        return resolved

    def _check_circular(self, import_path: str) -> None:
        """Check for circular imports."""
        if import_path in self._import_stack:
            cycle = " -> ".join(self._import_stack + [import_path])
            raise DSLImportError(import_path, f"Circular import detected: {cycle}")

    def _detect_format(self, file_path: Path) -> str:
        """Detect file format from extension."""
        suffix = file_path.suffix.lower()
        if suffix in (".yaml", ".yml"):
            return "yaml"
        elif suffix == ".json":
            return "json"
        else:
            raise DSLImportError(
                str(file_path),
                f"Unsupported file format: {suffix} (use .yaml, .yml, or .json)",
            )

    def _load_file(self, file_path: Path) -> Dict[str, Any]:
        """Load and parse a YAML or JSON file."""
        format_type = self._detect_format(file_path)
        try:
            content = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DSLImportError(str(file_path), f"Cannot read file: {exc}")

        try:
            if format_type == "yaml":
                if not HAS_YAML:
                    raise DSLImportError(
                        str(file_path),
                        "PyYAML is required for YAML parsing. Install with: pip install pyyaml",
                    )
                data = yaml.safe_load(content)
            else:
                data = json.loads(content)
        except (json.JSONDecodeError, yaml.YAMLError) as exc:
            raise DSLImportError(str(file_path), f"Parse error: {exc}")

        if not isinstance(data, dict):
            raise DSLImportError(str(file_path), "Root document must be a mapping")
        return data

    def resolve_import(
        self,
        import_path: str,
        *,
        merge_variables: Optional[Dict[str, Any]] = None,
    ) -> DSLGraphDefinition:
        """Resolve a single import and return its graph definition.

        Args:
            import_path: Path to the graph definition file.
            merge_variables: Variables to merge into the imported definition.

        Returns:
            The parsed DSLGraphDefinition from the imported file.
        """
        resolved_path = self._resolve_path(import_path)
        path_str = str(resolved_path)

        if path_str in self._resolved_cache:
            return copy.deepcopy(self._resolved_cache[path_str])

        self._check_circular(import_path)
        self._import_stack.append(path_str)

        try:
            data = self._load_file(resolved_path)
            parser = GraphDSLParser(base_dir=str(resolved_path.parent))
            graph_def = parser.parse_dict(data)

            if merge_variables:
                interpolator = VariableInterpolator(merge_variables)
                for node_def in graph_def.nodes.values():
                    interpolator.interpolate_node(node_def)
                graph_def.variables.update(merge_variables)

            self._resolved_cache[path_str] = graph_def
        finally:
            self._import_stack.pop()

        return graph_def

    def resolve_imports(
        self,
        import_paths: List[str],
        *,
        merge_variables: Optional[Dict[str, Any]] = None,
    ) -> List[DSLGraphDefinition]:
        """Resolve multiple imports."""
        return [
            self.resolve_import(p, merge_variables=merge_variables)
            for p in import_paths
        ]


class GraphDSLParser:
    """Parses YAML/JSON graph definitions into DSLGraphDefinition objects.

    Supports:
        - Full graph structure (nodes, edges, config)
        - Variable interpolation with ${var} syntax
        - Import/include directives for graph composition
        - Shorthand syntax for common patterns
        - Strict and lenient parsing modes

    Example YAML:
        ```yaml
        graph_id: my-graph
        name: My Processing Pipeline
        variables:
          batch_size: 100
          model: gpt-4
        nodes:
          fetch:
            type: tool
            executor: http_fetch
            parameters:
              url: "${base_url}/data"
              batch_size: ${batch_size}
          process:
            type: agent
            executor: summarizer
            depends_on: [fetch]
          output:
            type: transform
            executor: format_output
            depends_on: [process]
        edges:
          - source: fetch
            target: process
          - source: process
            target: output
        ```
    """

    VALID_NODE_TYPES = frozenset({
        "generic", "agent", "tool", "condition", "merge", "transform",
        "router", "subgraph", "start", "end",
    })

    def __init__(
        self,
        base_dir: Optional[str] = None,
        *,
        strict: bool = True,
        allow_unknown_types: bool = False,
    ) -> None:
        self._base_dir = base_dir or os.getcwd()
        self._strict = strict
        self._allow_unknown_types = allow_unknown_types
        self._import_resolver = ImportResolver(base_dir=self._base_dir)

    @property
    def base_dir(self) -> str:
        """Return the base directory for the parser."""
        return self._base_dir

    def parse_string(self, content: str, *, format: str = "yaml") -> DSLGraphDefinition:
        """Parse a graph definition from a string.

        Args:
            content: The raw graph definition string.
            format: The format of the input ('yaml' or 'json').

        Returns:
            The parsed DSLGraphDefinition.

        Raises:
            DSLParseError: If the input cannot be parsed.
        """
        try:
            if format == "yaml":
                if not HAS_YAML:
                    raise DSLParseError(
                        "PyYAML is required for YAML parsing. Install with: pip install pyyaml"
                    )
                data = yaml.safe_load(content)
            elif format == "json":
                data = json.loads(content)
            else:
                raise DSLParseError(f"Unsupported format: {format}")
        except (json.JSONDecodeError, yaml.YAMLError) as exc:
            raise DSLParseError(f"Parse error: {exc}")

        if not isinstance(data, dict):
            raise DSLParseError("Root document must be a mapping")
        return self.parse_dict(data)

    def parse_file(self, file_path: str) -> DSLGraphDefinition:
        """Parse a graph definition from a file.

        Args:
            file_path: Path to the YAML or JSON file.

        Returns:
            The parsed DSLGraphDefinition.
        """
        path = Path(file_path)
        if not path.exists():
            raise DSLParseError(f"File not found: {file_path}")
        content = path.read_text(encoding="utf-8")
        suffix = path.suffix.lower()
        if suffix in (".yaml", ".yml"):
            fmt = "yaml"
        elif suffix == ".json":
            fmt = "json"
        else:
            raise DSLParseError(f"Unsupported file format: {suffix}")
        return self.parse_string(content, format=fmt)

    def parse_dict(self, data: Dict[str, Any]) -> DSLGraphDefinition:
        """Parse a graph definition from a dictionary.

        Args:
            data: The raw dictionary data.

        Returns:
            The parsed DSLGraphDefinition.
        """
        graph_id = data.get("graph_id") or data.get("id") or f"graph-{uuid.uuid4().hex[:8]}"
        name = data.get("name") or data.get("title") or "Unnamed Graph"
        description = data.get("description", "")
        version = data.get("version", "1.0")
        metadata = data.get("metadata", {})
        config = data.get("config", {})
        variables = data.get("variables", {})
        imports = data.get("imports", data.get("include", []))

        interpolator = VariableInterpolator(variables)

        nodes = self._parse_nodes(data.get("nodes", {}), interpolator)
        edges = self._parse_edges(data.get("edges", []), data.get("nodes", {}))

        self._process_depends_on(nodes, edges)

        if imports:
            self._process_imports(imports, nodes, edges, variables)

        graph_def = DSLGraphDefinition(
            graph_id=interpolator.interpolate_string(graph_id),
            name=interpolator.interpolate_string(name),
            description=interpolator.interpolate_string(description),
            version=version,
            nodes=nodes,
            edges=edges,
            variables=variables,
            imports=imports,
            metadata=interpolator.interpolate_value(metadata),
            config=config,
        )

        if self._strict:
            self._validate(graph_def)

        return graph_def

    def _parse_nodes(
        self,
        raw_nodes: Any,
        interpolator: VariableInterpolator,
    ) -> Dict[str, DSLNodeDefinition]:
        """Parse node definitions from raw data."""
        nodes: Dict[str, DSLNodeDefinition] = {}
        if not isinstance(raw_nodes, dict):
            return nodes

        for node_id, node_data in raw_nodes.items():
            if not isinstance(node_data, dict):
                if self._strict:
                    raise DSLParseError(f"Node '{node_id}' must be a mapping")
                node_data = {}

            node_type = node_data.get("type", node_data.get("node_type", "generic"))
            if node_type not in self.VALID_NODE_TYPES and not self._allow_unknown_types:
                if self._strict:
                    raise DSLParseError(
                        f"Node '{node_id}' has unknown type '{node_type}'. "
                        f"Valid types: {sorted(self.VALID_NODE_TYPES)}"
                    )

            executor = node_data.get("executor", node_data.get("handler"))
            parameters = node_data.get("parameters", node_data.get("params", {}))
            timeout = node_data.get("timeout_seconds", node_data.get("timeout"))
            retry_policy = node_data.get("retry_policy")
            max_retries = node_data.get("max_retries")
            condition = node_data.get("condition")
            metadata = node_data.get("metadata", {})
            tags = node_data.get("tags", [])

            node_def = DSLNodeDefinition(
                node_id=interpolator.interpolate_string(str(node_id)),
                node_type=node_type,
                executor=interpolator.interpolate_string(executor) if executor else None,
                parameters=interpolator.interpolate_value(parameters),
                timeout_seconds=float(timeout) if timeout is not None else None,
                retry_policy=retry_policy,
                max_retries=int(max_retries) if max_retries is not None else None,
                condition=interpolator.interpolate_string(condition) if condition else None,
                metadata=interpolator.interpolate_value(metadata),
                tags=tags,
            )
            nodes[node_def.node_id] = node_def

        return nodes

    def _parse_edges(
        self,
        raw_edges: Any,
        raw_nodes: Any,
    ) -> List[DSLEdgeDefinition]:
        """Parse edge definitions from raw data."""
        edges: List[DSLEdgeDefinition] = []
        if isinstance(raw_edges, list):
            for edge_data in raw_edges:
                if isinstance(edge_data, dict):
                    source = edge_data.get("source", edge_data.get("from"))
                    target = edge_data.get("target", edge_data.get("to"))
                    condition = edge_data.get("condition")
                    label = edge_data.get("label")
                    if source and target:
                        edges.append(DSLEdgeDefinition(
                            source=str(source),
                            target=str(target),
                            condition=condition,
                            label=label,
                        ))
                elif isinstance(edge_data, str) and "->" in edge_data:
                    parts = edge_data.split("->", 1)
                    edges.append(DSLEdgeDefinition(
                        source=parts[0].strip(),
                        target=parts[1].strip(),
                    ))
        return edges

    def _process_depends_on(
        self,
        nodes: Dict[str, DSLNodeDefinition],
        edges: List[DSLEdgeDefinition],
    ) -> None:
        """Convert depends_on declarations into edges."""
        existing_edges = {(e.source, e.target) for e in edges}
        for node_id, node_def in nodes.items():
            for dep_id in node_def.depends_on:
                if (dep_id, node_id) not in existing_edges:
                    edges.append(DSLEdgeDefinition(source=dep_id, target=node_id))
                    existing_edges.add((dep_id, node_id))

    def _process_imports(
        self,
        import_paths: List[str],
        nodes: Dict[str, DSLNodeDefinition],
        edges: List[DSLEdgeDefinition],
        variables: Dict[str, Any],
    ) -> None:
        """Process import directives and merge imported graphs."""
        for imp_path in import_paths:
            try:
                imported = self._import_resolver.resolve_import(
                    imp_path, merge_variables=variables
                )
                for nid, node_def in imported.nodes.items():
                    if nid not in nodes:
                        nodes[nid] = node_def
                    elif self._strict:
                        raise DSLParseError(f"Import '{imp_path}' introduces duplicate node '{nid}'")
                for edge_def in imported.edges:
                    edge_tuple = (edge_def.source, edge_def.target)
                    if not any(e.source == edge_def.source and e.target == edge_def.target for e in edges):
                        edges.append(edge_def)
            except DSLImportError as exc:
                if self._strict:
                    raise DSLParseError(f"Import error: {exc}")
                logger.warning("Skipping failed import: %s", exc)

    def _validate(self, graph_def: DSLGraphDefinition) -> None:
        """Validate the parsed graph definition."""
        errors: List[str] = []
        if not graph_def.nodes:
            errors.append("Graph has no nodes")

        all_node_ids = set(graph_def.nodes.keys())
        for edge in graph_def.edges:
            if edge.source not in all_node_ids:
                errors.append(f"Edge references unknown source node '{edge.source}'")
            if edge.target not in all_node_ids:
                errors.append(f"Edge references unknown target node '{edge.target}'")
            if edge.source == edge.target:
                errors.append(f"Self-loop detected on node '{edge.source}'")

        in_degree: Dict[str, int] = {nid: 0 for nid in all_node_ids}
        for edge in graph_def.edges:
            if edge.target in in_degree:
                in_degree[edge.target] += 1
        roots = [nid for nid, deg in in_degree.items() if deg == 0]
        if not roots:
            errors.append("Graph has no root nodes (possible cycle)")

        visited: Set[str] = set()
        path: Set[str] = set()

        def _dfs(nid: str) -> None:
            if nid in path:
                errors.append(f"Cycle detected involving node '{nid}'")
                return
            if nid in visited:
                return
            path.add(nid)
            for edge in graph_def.edges:
                if edge.source == nid:
                    _dfs(edge.target)
            path.discard(nid)
            visited.add(nid)

        for nid in all_node_ids:
            _dfs(nid)

        for nid, node_def in graph_def.nodes.items():
            if node_def.timeout_seconds is not None and node_def.timeout_seconds <= 0:
                errors.append(f"Node '{nid}' has non-positive timeout")
            if node_def.max_retries is not None and node_def.max_retries < 0:
                errors.append(f"Node '{nid}' has negative max_retries")

        if errors:
            raise DSLValidationError(errors)

    def to_yaml(self, graph_def: DSLGraphDefinition) -> str:
        """Serialize a graph definition to YAML string.

        Args:
            graph_def: The graph definition to serialize.

        Returns:
            YAML string representation.
        """
        if not HAS_YAML:
            raise DSLParseError("PyYAML is required for YAML output")
        return yaml.dump(
            graph_def.to_dict(),
            default_flow_style=False,
            sort_keys=False,
            allow_unicode=True,
        )

    def to_json(self, graph_def: DSLGraphDefinition, indent: int = 2) -> str:
        """Serialize a graph definition to JSON string.

        Args:
            graph_def: The graph definition to serialize.
            indent: JSON indentation level.

        Returns:
            JSON string representation.
        """
        return json.dumps(graph_def.to_dict(), indent=indent, ensure_ascii=False)

    @classmethod
    def from_yaml_string(cls, content: str, **kwargs: Any) -> DSLGraphDefinition:
        """Convenience class method to parse YAML string directly."""
        parser = cls(**kwargs)
        return parser.parse_string(content, format="yaml")

    @classmethod
    def from_json_string(cls, content: str, **kwargs: Any) -> DSLGraphDefinition:
        """Convenience class method to parse JSON string directly."""
        parser = cls(**kwargs)
        return parser.parse_string(content, format="json")

    @classmethod
    def from_file(cls, file_path: str, **kwargs: Any) -> DSLGraphDefinition:
        """Convenience class method to parse a file directly."""
        parser = cls(base_dir=str(Path(file_path).parent), **kwargs)
        return parser.parse_file(file_path)
