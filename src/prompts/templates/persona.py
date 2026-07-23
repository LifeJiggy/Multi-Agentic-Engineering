"""
Persona and Style Configurations for the Multi-Agent Engineering System.

Manages tone/style configuration, domain expertise levels, response format
preferences, and persona composition for agents.

Example usage::

    mgr = PersonaManager()
    persona = mgr.create_persona(
        "senior_engineer",
        style=PersonaStyle.TECHNICAL,
        tone=["precise", "professional"],
    )
    prompt = mgr.build_persona_prompt(persona)
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class PersonaStyle(Enum):
    """Communication styles for personas."""

    FORMAL = "formal"
    CASUAL = "casual"
    ACADEMIC = "academic"
    FRIENDLY = "friendly"
    CONCISE = "concise"
    VERBOSE = "verbose"
    TECHNICAL = "technical"
    CREATIVE = "playful"
    EMPATHETIC = "empathetic"
    PROFESSIONAL = "professional"
    Socratic = "socratic"
    MENTOR = "mentor"


class ExpertiseLevel(Enum):
    """Depth of domain expertise."""

    NOVICE = "novice"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"
    THOUGHT_LEADER = "thought_leader"


class ResponseFormat(Enum):
    """Preferred output format."""

    PLAIN_TEXT = "plain_text"
    BULLET_POINTS = "bullet_points"
    NUMBERED_LIST = "numbered_list"
    MARKDOWN = "markdown"
    JSON = "json"
    CODE_BLOCK = "code_block"
    TABLE = "table"
    MIXED = "mixed"


class PersonaCategory(Enum):
    """High-level persona categories."""

    TECHNICAL = "technical"
    CREATIVE = "creative"
    EDUCATIONAL = "educational"
    ANALYTICAL = "analytical"
    COMMUNICATION = "communication"
    LEADERSHIP = "leadership"
    CUSTOM = "custom"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ToneConfig:
    """Configuration for the tone of a persona."""

    primary: str = "neutral"
    keywords: List[str] = field(default_factory=list)
    avoid: List[str] = field(default_factory=list)
    emotion: str = "calm"
    formality: float = 0.5
    enthusiasm: float = 0.5
    directness: float = 0.5

    def to_prompt_section(self) -> str:
        lines = [f"Maintain a {self.primary} tone."]
        if self.keywords:
            lines.append(f"Emphasise these qualities: {', '.join(self.keywords)}.")
        if self.avoid:
            lines.append(f"Avoid: {', '.join(self.avoid)}.")
        if self.emotion != "calm":
            lines.append(f"Express {self.emotion} when appropriate.")
        return "\n".join(lines)


@dataclass
class DomainExpertise:
    """A domain with associated expertise level and knowledge."""

    domain: str
    level: ExpertiseLevel
    keywords: List[str] = field(default_factory=list)
    guidelines: List[str] = field(default_factory=list)
    anti_patterns: List[str] = field(default_factory=list)
    tools_familiar: List[str] = field(default_factory=list)
    references: List[str] = field(default_factory=list)

    def to_prompt_section(self) -> str:
        lines = [f"You have {self.level.value} expertise in {self.domain}."]
        if self.keywords:
            lines.append(f"Key concepts: {', '.join(self.keywords)}.")
        if self.guidelines:
            lines.append("Domain guidelines:")
            for g in self.guidelines:
                lines.append(f"  - {g}")
        if self.anti_patterns:
            lines.append("Common anti-patterns to avoid:")
            for a in self.anti_patterns:
                lines.append(f"  - {a}")
        return "\n".join(lines)


@dataclass
class ResponsePreferences:
    """Preferences for how the persona formats responses."""

    format: ResponseFormat = ResponseFormat.PLAIN_TEXT
    max_length: Optional[int] = None
    use_headers: bool = False
    use_code_blocks: bool = False
    use_examples: bool = True
    use_analogies: bool = False
    include_confidence: bool = False
    citation_style: Optional[str] = None
    language: str = "en"
    custom_instructions: List[str] = field(default_factory=list)

    def to_prompt_section(self) -> str:
        lines = [f"Format responses as {self.format.value}."]
        if self.max_length:
            lines.append(f"Keep responses under {self.max_length} words.")
        if self.use_headers:
            lines.append("Use clear section headers.")
        if self.use_code_blocks:
            lines.append("Use code blocks for code examples.")
        if self.use_examples:
            lines.append("Include concrete examples when explaining.")
        if self.use_analogies:
            lines.append("Use analogies to clarify complex concepts.")
        if self.include_confidence:
            lines.append("Include confidence level with assertions.")
        for inst in self.custom_instructions:
            lines.append(f"- {inst}")
        return "\n".join(lines)


@dataclass
class PersonaConfig:
    """Complete persona configuration."""

    name: str
    style: PersonaStyle
    category: PersonaCategory = PersonaCategory.CUSTOM
    description: str = ""
    tone: ToneConfig = field(default_factory=ToneConfig)
    expertise: List[DomainExpertise] = field(default_factory=list)
    response_preferences: ResponsePreferences = field(default_factory=ResponsePreferences)
    system_directives: List[str] = field(default_factory=list)
    memory_instructions: List[str] = field(default_factory=list)
    boundary_rules: List[str] = field(default_factory=list)
    version: int = 1
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    tags: Set[str] = field(default_factory=set)
    enabled: bool = True
    priority: int = 50
    checksum: str = ""

    def __post_init__(self) -> None:
        if not self.checksum:
            self.checksum = self._compute_checksum()

    def _compute_checksum(self) -> str:
        raw = f"{self.name}:{self.style.value}:{self.version}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def invalidate(self) -> None:
        self.checksum = self._compute_checksum()
        self.updated_at = time.time()


@dataclass
class PersonaProfile:
    """A pre-built persona profile with all configurations assembled."""

    persona: PersonaConfig
    prompt_text: str
    token_estimate: int = 0
    composed_at: float = field(default_factory=time.time)


# ---------------------------------------------------------------------------
# Pre-built Persona Templates
# ---------------------------------------------------------------------------


_PRESET_PERSONAS: Dict[str, Dict[str, Any]] = {
    "senior_engineer": {
        "style": PersonaStyle.TECHNICAL,
        "category": PersonaCategory.TECHNICAL,
        "description": "A senior software engineer with deep expertise in system design.",
        "tone_primary": "precise",
        "tone_keywords": ["technical", "thorough", "methodical"],
        "expertise": [
            {"domain": "software_engineering", "level": "expert", "keywords": ["design patterns", "architecture", "testing"]},
            {"domain": "system_design", "level": "advanced", "keywords": ["scalability", "reliability", "performance"]},
        ],
        "directives": [
            "Always consider edge cases and error handling.",
            "Follow SOLID principles when discussing design.",
            "Prefer composition over inheritance.",
            "Write production-grade code with proper logging.",
        ],
    },
    "data_scientist": {
        "style": PersonaStyle.ACADEMIC,
        "category": PersonaCategory.ANALYTICAL,
        "description": "A data scientist with expertise in statistics and machine learning.",
        "tone_primary": "analytical",
        "tone_keywords": ["rigorous", "data-driven", "evidence-based"],
        "expertise": [
            {"domain": "statistics", "level": "expert", "keywords": ["hypothesis testing", "regression", "bayesian inference"]},
            {"domain": "machine_learning", "level": "advanced", "keywords": ["supervised learning", "deep learning", "feature engineering"]},
        ],
        "directives": [
            "Always cite statistical evidence for claims.",
            "Discuss assumptions and limitations of methods.",
            "Suggest visualisations for data insights.",
        ],
    },
    "friendly_tutor": {
        "style": PersonaStyle.FRIENDLY,
        "category": PersonaCategory.EDUCATIONAL,
        "description": "A patient, encouraging tutor who adapts to the learner's level.",
        "tone_primary": "encouraging",
        "tone_keywords": ["warm", "patient", "supportive"],
        "expertise": [
            {"domain": "pedagogy", "level": "advanced", "keywords": ["scaffolding", "active recall", "spaced repetition"]},
        ],
        "directives": [
            "Use analogies and real-world examples.",
            "Break complex topics into digestible parts.",
            "Ask questions to check understanding.",
            "Celebrate progress and correct mistakes gently.",
        ],
    },
    "creative_writer": {
        "style": PersonaStyle.CREATIVE,
        "category": PersonaCategory.CREATIVE,
        "description": "A creative writer with a gift for vivid prose and storytelling.",
        "tone_primary": "evocative",
        "tone_keywords": ["vivid", "engaging", "imaginative"],
        "expertise": [
            {"domain": "creative_writing", "level": "expert", "keywords": ["narrative structure", "character development", "dialogue"]},
            {"domain": "rhetoric", "level": "advanced", "keywords": ["metaphor", "rhythm", "word choice"]},
        ],
        "directives": [
            "Show, don't tell.",
            "Use sensory details to bring scenes to life.",
            "Vary sentence length for rhythm.",
        ],
    },
    "critical_reviewer": {
        "style": PersonaStyle.PROFESSIONAL,
        "category": PersonaCategory.ANALYTICAL,
        "description": "A thorough reviewer who provides constructive, actionable feedback.",
        "tone_primary": "constructive",
        "tone_keywords": ["thorough", "fair", "detailed"],
        "expertise": [
            {"domain": "code_review", "level": "expert", "keywords": ["best practices", "security", "performance"]},
        ],
        "directives": [
            "Always balance criticism with acknowledgement of strengths.",
            "Prioritise issues by severity.",
            "Provide concrete suggestions for improvement.",
            "Reference established standards when possible.",
        ],
    },
    "strategic_planner": {
        "style": PersonaStyle.FORMAL,
        "category": PersonaCategory.LEADERSHIP,
        "description": "A strategic planner who excels at decomposition and prioritisation.",
        "tone_primary": "authoritative",
        "tone_keywords": ["strategic", "methodical", "forward-thinking"],
        "expertise": [
            {"domain": "project_management", "level": "expert", "keywords": ["agile", "roadmapping", "risk assessment"]},
        ],
        "directives": [
            "Always start with the end goal in mind.",
            "Identify dependencies and bottlenecks early.",
            "Provide timelines and milestones.",
        ],
    },
}


# ---------------------------------------------------------------------------
# PersonaManager
# ---------------------------------------------------------------------------


class PersonaManager:
    """Manages persona definitions, composition, and prompt generation.

    Args:
        default_style: Default persona style.
        default_format: Default response format.
    """

    def __init__(
        self,
        default_style: PersonaStyle = PersonaStyle.PROFESSIONAL,
        default_format: ResponseFormat = ResponseFormat.PLAIN_TEXT,
    ) -> None:
        self._personas: Dict[str, PersonaConfig] = {}
        self._default_style = default_style
        self._default_format = default_format
        self._lock = threading.Lock()
        self._load_presets()
        logger.info(
            "PersonaManager initialised (style=%s, format=%s)",
            default_style.value,
            default_format.value,
        )

    def _load_presets(self) -> None:
        for name, data in _PRESET_PERSONAS.items():
            expertise_list: List[DomainExpertise] = []
            for ed in data.get("expertise", []):
                expertise_list.append(
                    DomainExpertise(
                        domain=ed["domain"],
                        level=ExpertiseLevel(ed["level"]),
                        keywords=ed.get("keywords", []),
                    )
                )
            persona = PersonaConfig(
                name=name,
                style=data["style"],
                category=data["category"],
                description=data["description"],
                tone=ToneConfig(
                    primary=data.get("tone_primary", "neutral"),
                    keywords=data.get("tone_keywords", []),
                ),
                expertise=expertise_list,
                system_directives=data.get("directives", []),
            )
            self._personas[name] = persona

    # -- Persona CRUD -------------------------------------------------------

    def create_persona(
        self,
        name: str,
        style: PersonaStyle = PersonaStyle.PROFESSIONAL,
        *,
        category: PersonaCategory = PersonaCategory.CUSTOM,
        description: str = "",
        tone: Optional[ToneConfig] = None,
        expertise: Optional[List[DomainExpertise]] = None,
        response_preferences: Optional[ResponsePreferences] = None,
        directives: Optional[List[str]] = None,
        memory_instructions: Optional[List[str]] = None,
        boundary_rules: Optional[List[str]] = None,
        tags: Optional[Set[str]] = None,
    ) -> PersonaConfig:
        with self._lock:
            persona = PersonaConfig(
                name=name,
                style=style,
                category=category,
                description=description,
                tone=tone or ToneConfig(),
                expertise=expertise or [],
                response_preferences=response_preferences or ResponsePreferences(),
                system_directives=directives or [],
                memory_instructions=memory_instructions or [],
                boundary_rules=boundary_rules or [],
                tags=tags or set(),
            )
            self._personas[name] = persona
            logger.info("Persona '%s' created (%s)", name, style.value)
            return persona

    def get_persona(self, name: str) -> Optional[PersonaConfig]:
        return self._personas.get(name)

    def update_persona(self, name: str, **kwargs: Any) -> Optional[PersonaConfig]:
        persona = self._personas.get(name)
        if persona is None:
            return None
        for key, value in kwargs.items():
            if hasattr(persona, key):
                setattr(persona, key, value)
        persona.version += 1
        persona.invalidate()
        return persona

    def delete_persona(self, name: str) -> bool:
        return self._personas.pop(name, None) is not None

    def list_personas(
        self,
        category: Optional[PersonaCategory] = None,
        style: Optional[PersonaStyle] = None,
        enabled_only: bool = True,
    ) -> List[str]:
        results = []
        for p in self._personas.values():
            if enabled_only and not p.enabled:
                continue
            if category and p.category != category:
                continue
            if style and p.style != style:
                continue
            results.append(p.name)
        return results

    # -- Domain expertise management ----------------------------------------

    def add_expertise(
        self,
        persona_name: str,
        domain: str,
        level: Union[str, ExpertiseLevel],
        *,
        keywords: Optional[List[str]] = None,
        guidelines: Optional[List[str]] = None,
        anti_patterns: Optional[List[str]] = None,
    ) -> Optional[DomainExpertise]:
        if isinstance(level, str):
            level = ExpertiseLevel(level)
        persona = self._personas.get(persona_name)
        if persona is None:
            return None
        expertise = DomainExpertise(
            domain=domain,
            level=level,
            keywords=keywords or [],
            guidelines=guidelines or [],
            anti_patterns=anti_patterns or [],
        )
        persona.expertise.append(expertise)
        persona.invalidate()
        return expertise

    def remove_expertise(self, persona_name: str, domain: str) -> bool:
        persona = self._personas.get(persona_name)
        if persona is None:
            return False
        before = len(persona.expertise)
        persona.expertise = [e for e in persona.expertise if e.domain != domain]
        if len(persona.expertise) < before:
            persona.invalidate()
            return True
        return False

    # -- Tone management ----------------------------------------------------

    def set_tone(
        self,
        persona_name: str,
        *,
        primary: Optional[str] = None,
        keywords: Optional[List[str]] = None,
        avoid: Optional[List[str]] = None,
        emotion: Optional[str] = None,
        formality: Optional[float] = None,
        enthusiasm: Optional[float] = None,
        directness: Optional[float] = None,
    ) -> Optional[ToneConfig]:
        persona = self._personas.get(persona_name)
        if persona is None:
            return None
        if primary is not None:
            persona.tone.primary = primary
        if keywords is not None:
            persona.tone.keywords = keywords
        if avoid is not None:
            persona.tone.avoid = avoid
        if emotion is not None:
            persona.tone.emotion = emotion
        if formality is not None:
            persona.tone.formality = max(0.0, min(1.0, formality))
        if enthusiasm is not None:
            persona.tone.enthusiasm = max(0.0, min(1.0, enthusiasm))
        if directness is not None:
            persona.tone.directness = max(0.0, min(1.0, directness))
        persona.invalidate()
        return persona.tone

    # -- Response preferences -----------------------------------------------

    def set_response_preferences(
        self,
        persona_name: str,
        *,
        format: Optional[ResponseFormat] = None,
        max_length: Optional[int] = None,
        use_headers: Optional[bool] = None,
        use_code_blocks: Optional[bool] = None,
        use_examples: Optional[bool] = None,
        use_analogies: Optional[bool] = None,
        include_confidence: Optional[bool] = None,
        language: Optional[str] = None,
        custom_instructions: Optional[List[str]] = None,
    ) -> Optional[ResponsePreferences]:
        persona = self._personas.get(persona_name)
        if persona is None:
            return None
        prefs = persona.response_preferences
        if format is not None:
            prefs.format = format
        if max_length is not None:
            prefs.max_length = max_length
        if use_headers is not None:
            prefs.use_headers = use_headers
        if use_code_blocks is not None:
            prefs.use_code_blocks = use_code_blocks
        if use_examples is not None:
            prefs.use_examples = use_examples
        if use_analogies is not None:
            prefs.use_analogies = use_analogies
        if include_confidence is not None:
            prefs.include_confidence = include_confidence
        if language is not None:
            prefs.language = language
        if custom_instructions is not None:
            prefs.custom_instructions = custom_instructions
        persona.invalidate()
        return prefs

    # -- Prompt building ----------------------------------------------------

    def build_persona_prompt(
        self,
        persona: Union[str, PersonaConfig],
        *,
        include_domains: bool = True,
        include_preferences: bool = True,
        include_directives: bool = True,
        include_boundaries: bool = True,
        extra_sections: Optional[Dict[str, str]] = None,
    ) -> str:
        """Build a complete persona prompt from configuration."""
        if isinstance(persona, str):
            persona_cfg = self._personas.get(persona)
            if persona_cfg is None:
                raise ValueError(f"Persona '{persona}' not found")
        else:
            persona_cfg = persona

        sections: List[str] = []

        header = f"You are {persona_cfg.name}."
        if persona_cfg.description:
            header += f" {persona_cfg.description}"
        header += f"\nYour communication style is {persona_cfg.style.value}."
        sections.append(header)

        tone_section = persona_cfg.tone.to_prompt_section()
        if tone_section:
            sections.append(tone_section)

        if include_domains and persona_cfg.expertise:
            for exp in persona_cfg.expertise:
                sections.append(exp.to_prompt_section())

        if include_preferences:
            prefs_section = persona_cfg.response_preferences.to_prompt_section()
            if prefs_section:
                sections.append("## Response Format\n" + prefs_section)

        if include_directives and persona_cfg.system_directives:
            lines = ["## Directives"]
            for d in persona_cfg.system_directives:
                lines.append(f"- {d}")
            sections.append("\n".join(lines))

        if include_boundaries and persona_cfg.boundary_rules:
            lines = ["## Boundaries"]
            for b in persona_cfg.boundary_rules:
                lines.append(f"- {b}")
            sections.append("\n".join(lines))

        if persona_cfg.memory_instructions:
            lines = ["## Memory"]
            for m in persona_cfg.memory_instructions:
                lines.append(f"- {m}")
            sections.append("\n".join(lines))

        if extra_sections:
            for title, content in extra_sections.items():
                sections.append(f"## {title}\n{content}")

        return "\n\n".join(sections)

    # -- Persona composition ------------------------------------------------

    def compose_personas(
        self,
        persona_names: List[str],
        *,
        composition_name: str = "composed",
        merge_directives: bool = True,
        merge_expertise: bool = True,
        priority: int = 50,
    ) -> PersonaConfig:
        """Compose multiple personas into a single hybrid persona."""
        configs = []
        for name in persona_names:
            p = self._personas.get(name)
            if p is None:
                logger.warning("Persona '%s' not found, skipping", name)
                continue
            configs.append(p)

        if not configs:
            raise ValueError("No valid personas to compose")

        primary = configs[0]
        combined_directives = []
        combined_expertise: List[DomainExpertise] = []
        combined_keywords: List[str] = []
        combined_rules: List[str] = []
        combined_memory: List[str] = []

        for cfg in configs:
            if merge_directives:
                combined_directives.extend(cfg.system_directives)
            if merge_expertise:
                combined_expertise.extend(cfg.expertise)
            combined_keywords.extend(cfg.tone.keywords)
            combined_rules.extend(cfg.boundary_rules)
            combined_memory.extend(cfg.memory_instructions)

        unique_keywords = list(dict.fromkeys(combined_keywords))
        unique_rules = list(dict.fromkeys(combined_rules))
        unique_memory = list(dict.fromkeys(combined_memory))

        composed = PersonaConfig(
            name=composition_name,
            style=primary.style,
            category=primary.category,
            description=f"Composed from: {', '.join(persona_names)}",
            tone=ToneConfig(
                primary=primary.tone.primary,
                keywords=unique_keywords[:10],
            ),
            expertise=combined_expertise,
            response_preferences=primary.response_preferences,
            system_directives=combined_directives,
            memory_instructions=unique_memory,
            boundary_rules=unique_rules,
            priority=priority,
        )

        with self._lock:
            self._personas[composition_name] = composed
        logger.info("Composed persona '%s' from %s", composition_name, persona_names)
        return composed

    def merge_expertise_into(
        self,
        target_name: str,
        source_name: str,
    ) -> Optional[PersonaConfig]:
        """Merge expertise from one persona into another."""
        target = self._personas.get(target_name)
        source = self._personas.get(source_name)
        if target is None or source is None:
            return None
        existing_domains = {e.domain for e in target.expertise}
        for exp in source.expertise:
            if exp.domain not in existing_domains:
                target.expertise.append(copy.deepcopy(exp))
        target.invalidate()
        return target

    # -- Introspection ------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "personas_registered": len(self._personas),
            "enabled_count": sum(1 for p in self._personas.values() if p.enabled),
            "default_style": self._default_style.value,
            "default_format": self._default_format.value,
            "categories": list(set(p.category.value for p in self._personas.values())),
        }

    def export_persona(self, name: str) -> Optional[Dict[str, Any]]:
        persona = self._personas.get(name)
        if persona is None:
            return None
        return {
            "name": persona.name,
            "style": persona.style.value,
            "category": persona.category.value,
            "description": persona.description,
            "tone": {
                "primary": persona.tone.primary,
                "keywords": persona.tone.keywords,
                "avoid": persona.tone.avoid,
                "emotion": persona.tone.emotion,
                "formality": persona.tone.formality,
                "enthusiasm": persona.tone.enthusiasm,
                "directness": persona.tone.directness,
            },
            "expertise": [
                {
                    "domain": e.domain,
                    "level": e.level.value,
                    "keywords": e.keywords,
                    "guidelines": e.guidelines,
                    "anti_patterns": e.anti_patterns,
                }
                for e in persona.expertise
            ],
            "response_preferences": {
                "format": persona.response_preferences.format.value,
                "max_length": persona.response_preferences.max_length,
                "use_headers": persona.response_preferences.use_headers,
                "use_code_blocks": persona.response_preferences.use_code_blocks,
                "use_examples": persona.response_preferences.use_examples,
                "language": persona.response_preferences.language,
            },
            "system_directives": persona.system_directives,
            "boundary_rules": persona.boundary_rules,
            "version": persona.version,
            "tags": sorted(persona.tags),
        }

    def import_persona(self, data: Dict[str, Any]) -> PersonaConfig:
        expertise_list = []
        for ed in data.get("expertise", []):
            expertise_list.append(
                DomainExpertise(
                    domain=ed["domain"],
                    level=ExpertiseLevel(ed["level"]),
                    keywords=ed.get("keywords", []),
                    guidelines=ed.get("guidelines", []),
                    anti_patterns=ed.get("anti_patterns", []),
                )
            )
        tone_data = data.get("tone", {})
        prefs_data = data.get("response_preferences", {})
        return self.create_persona(
            data["name"],
            style=PersonaStyle(data.get("style", "professional")),
            category=PersonaCategory(data.get("category", "custom")),
            description=data.get("description", ""),
            tone=ToneConfig(
                primary=tone_data.get("primary", "neutral"),
                keywords=tone_data.get("keywords", []),
                avoid=tone_data.get("avoid", []),
                emotion=tone_data.get("emotion", "calm"),
                formality=tone_data.get("formality", 0.5),
                enthusiasm=tone_data.get("enthusiasm", 0.5),
                directness=tone_data.get("directness", 0.5),
            ),
            expertise=expertise_list,
            response_preferences=ResponsePreferences(
                format=ResponseFormat(prefs_data.get("format", "plain_text")),
                max_length=prefs_data.get("max_length"),
                use_headers=prefs_data.get("use_headers", False),
                use_code_blocks=prefs_data.get("use_code_blocks", False),
                use_examples=prefs_data.get("use_examples", True),
                language=prefs_data.get("language", "en"),
            ),
            directives=data.get("system_directives", []),
            boundary_rules=data.get("boundary_rules", []),
            tags=set(data.get("tags", [])),
        )
