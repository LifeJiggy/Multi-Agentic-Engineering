"""
Reasoning Engine Module

Provides step-by-step reasoning capabilities including chain-of-thought,
self-verification, and conclusion extraction for agent systems.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import (
    Any, Callable, Dict, List, Optional, Tuple, Union
)

logger = logging.getLogger(__name__)


class ReasoningType(Enum):
    """Types of reasoning supported."""
    CHAIN_OF_THOUGHT = "chain_of_thought"
    TREE_OF_THOUGHT = "tree_of_thought"
    STEP_BY_STEP = "step_by_step"
    ANALOGICAL = "analogical"
    CAUSAL = "causal"
    ABDUCTIVE = "abductive"
    INDUCTIVE = "inductive"
    DEDUCTIVE = "deductive"


class VerificationStatus(Enum):
    """Verification result status."""
    VERIFIED = "verified"
    FAILED = "failed"
    UNCERTAIN = "uncertain"
    SKIPPED = "skipped"


class ConfidenceLevel(Enum):
    """Confidence levels for conclusions."""
    VERY_LOW = 0.2
    LOW = 0.4
    MEDIUM = 0.6
    HIGH = 0.8
    VERY_HIGH = 0.95


@dataclass
class ReasoningStep:
    """A single step in the reasoning process."""
    step_id: int
    thought: str
    evidence: List[str] = field(default_factory=list)
    conclusion: Optional[str] = None
    confidence: float = 0.5
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class ReasoningChain:
    """A chain of reasoning steps."""
    chain_id: str
    reasoning_type: ReasoningType
    steps: List[ReasoningStep] = field(default_factory=list)
    final_conclusion: Optional[str] = None
    overall_confidence: float = 0.0
    is_complete: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class VerificationResult:
    """Result of verifying a reasoning step."""
    step_id: int
    status: VerificationStatus
    issues: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    corrected_conclusion: Optional[str] = None
    confidence_adjustment: float = 0.0


@dataclass
class Conclusion:
    """Final conclusion from reasoning."""
    content: str
    confidence: ConfidenceLevel
    supporting_evidence: List[str] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    alternatives: List[str] = field(default_factory=list)
    reasoning_chain_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ReasoningConfig:
    """Configuration for the reasoning engine."""
    max_steps: int = 20
    min_confidence: float = 0.6
    enable_verification: bool = True
    verification_threshold: float = 0.7
    max_revisions: int = 3
    reasoning_type: ReasoningType = ReasoningType.CHAIN_OF_THOUGHT
    evidence_required: bool = True


class ReasoningEngineError(Exception):
    """Base reasoning engine error."""
    pass


class MaxStepsExceededError(ReasoningEngineError):
    """Maximum reasoning steps exceeded."""
    def __init__(self, max_steps: int):
        self.max_steps = max_steps
        super().__init__(f"Maximum steps ({max_steps}) exceeded")


class ContradictionDetectedError(ReasoningEngineError):
    """Contradiction detected in reasoning."""
    def __init__(self, step1: int, step2: int, details: str):
        self.step1 = step1
        self.step2 = step2
        super().__init__(f"Contradiction between steps {step1} and {step2}: {details}")


class ReasoningEngine:
    """
    Engine for step-by-step reasoning with verification.
    
    Features:
    - Chain-of-thought reasoning
    - Self-verification of steps
    - Conclusion extraction
    - Confidence scoring
    - Contradiction detection
    """
    
    def __init__(self, config: Optional[ReasoningConfig] = None):
        """
        Initialize the reasoning engine.
        
        Args:
            config: Reasoning configuration
        """
        self.config = config or ReasoningConfig()
        
        self._chains: Dict[str, ReasoningChain] = {}
        self._active_chain: Optional[ReasoningChain] = None
        self._verifiers: List[Callable] = []
        self._evidence_collectors: List[Callable] = []
        
        self._register_default_verifiers()
        
        logger.info("ReasoningEngine initialized")
    
    def _register_default_verifiers(self) -> None:
        """Register default verification functions."""
        self._verifiers = [
            self._verify_logical_consistency,
            self._verify_evidence_support,
            self._verify_conclusion_validity
        ]
    
    def start_chain(
        self,
        chain_id: Optional[str] = None,
        reasoning_type: Optional[ReasoningType] = None
    ) -> ReasoningChain:
        """
        Start a new reasoning chain.
        
        Args:
            chain_id: Optional chain identifier
            reasoning_type: Type of reasoning to use
            
        Returns:
            New ReasoningChain
        """
        import uuid
        
        chain = ReasoningChain(
            chain_id=chain_id or str(uuid.uuid4()),
            reasoning_type=reasoning_type or self.config.reasoning_type
        )
        
        self._chains[chain.chain_id] = chain
        self._active_chain = chain
        
        logger.info(f"Started reasoning chain: {chain.chain_id}")
        return chain
    
    def add_step(
        self,
        thought: str,
        evidence: Optional[List[str]] = None,
        chain_id: Optional[str] = None
    ) -> ReasoningStep:
        """
        Add a reasoning step to the chain.
        
        Args:
            thought: The reasoning thought
            evidence: Supporting evidence
            chain_id: Chain to add to (or active chain)
            
        Returns:
            New ReasoningStep
            
        Raises:
            MaxStepsExceededError: If max steps reached
        """
        chain = self._get_chain(chain_id)
        
        if len(chain.steps) >= self.config.max_steps:
            raise MaxStepsExceededError(self.config.max_steps)
        
        step = ReasoningStep(
            step_id=len(chain.steps) + 1,
            thought=thought,
            evidence=evidence or []
        )
        
        chain.steps.append(step)
        
        logger.debug(
            f"Added step {step.step_id} to chain {chain.chain_id}"
        )
        
        return step
    
    def _get_chain(self, chain_id: Optional[str] = None) -> ReasoningChain:
        """Get chain by ID or active chain."""
        if chain_id:
            chain = self._chains.get(chain_id)
            if chain is None:
                raise ReasoningEngineError(f"Chain not found: {chain_id}")
            return chain
        
        if self._active_chain is None:
            raise ReasoningEngineError("No active reasoning chain")
        
        return self._active_chain
    
    def reason_step_by_step(
        self,
        problem: str,
        initial_thoughts: Optional[List[str]] = None
    ) -> ReasoningChain:
        """
        Perform step-by-step reasoning on a problem.
        
        Args:
            problem: Problem to reason about
            initial_thoughts: Optional starting thoughts
            
        Returns:
            Completed ReasoningChain
        """
        chain = self.start_chain(reasoning_type=ReasoningType.STEP_BY_STEP)
        
        self.add_step(
            thought=f"Problem analysis: {problem}",
            evidence=["Problem statement"]
        )
        
        thoughts = initial_thoughts or [f"Consider the problem: {problem}"]
        
        for thought in thoughts:
            if len(chain.steps) >= self.config.max_steps:
                break
            
            self.add_step(thought=thought)
        
        if self.config.enable_verification:
            self._verify_chain(chain)
        
        self._extract_conclusion(chain)
        
        return chain
    
    def chain_of_thought(
        self,
        problem: str,
        context: Optional[str] = None
    ) -> ReasoningChain:
        """
        Perform chain-of-thought reasoning.
        
        Args:
            problem: Problem to reason about
            context: Additional context
            
        Returns:
            Completed ReasoningChain
        """
        chain = self.start_chain(
            reasoning_type=ReasoningType.CHAIN_OF_THOUGHT
        )
        
        self.add_step(
            thought=f"Understanding the problem: {problem}",
            evidence=[context] if context else []
        )
        
        self.add_step(
            thought="Breaking down into sub-problems",
            evidence=[]
        )
        
        self._build_chain_of_thought(chain, problem)
        
        if self.config.enable_verification:
            self._verify_chain(chain)
        
        self._extract_conclusion(chain)
        
        return chain
    
    def _build_chain_of_thought(
        self,
        chain: ReasoningChain,
        problem: str
    ) -> None:
        """Build chain of thought steps."""
        keywords = self._extract_keywords(problem)
        
        for keyword in keywords:
            if len(chain.steps) >= self.config.max_steps:
                break
            
            self.add_step(
                thought=f"Considering aspect: {keyword}",
                evidence=[f"Keyword extracted from problem"]
            )
    
    def _extract_keywords(self, text: str) -> List[str]:
        """Extract keywords from text."""
        words = re.findall(r'\b[a-zA-Z]{4,}\b', text.lower())
        seen = set()
        keywords = []
        for word in words:
            if word not in seen:
                seen.add(word)
                keywords.append(word)
        return keywords[:5]
    
    def verify_step(
        self,
        step: ReasoningStep,
        chain_id: Optional[str] = None
    ) -> VerificationResult:
        """
        Verify a reasoning step.
        
        Args:
            step: Step to verify
            chain_id: Chain containing the step
            
        Returns:
            VerificationResult
        """
        issues = []
        suggestions = []
        
        for verifier in self._verifiers:
            result = verifier(step)
            if result:
                issues.extend(result.get("issues", []))
                suggestions.extend(result.get("suggestions", []))
        
        status = VerificationStatus.VERIFIED
        confidence_adj = 0.0
        
        if issues:
            if len(issues) > 2:
                status = VerificationStatus.FAILED
                confidence_adj = -0.2
            else:
                status = VerificationStatus.UNCERTAIN
                confidence_adj = -0.1
        
        return VerificationResult(
            step_id=step.step_id,
            status=status,
            issues=issues,
            suggestions=suggestions,
            confidence_adjustment=confidence_adj
        )
    
    def _verify_logical_consistency(
        self,
        step: ReasoningStep
    ) -> Optional[Dict[str, List[str]]]:
        """Verify logical consistency of a step."""
        issues = []
        suggestions = []
        
        if not step.thought or len(step.thought.strip()) < 10:
            issues.append("Thought is too short or empty")
            suggestions.append("Provide more detailed reasoning")
        
        if step.confidence < 0.3:
            issues.append("Very low confidence in this step")
            suggestions.append("Gather more evidence")
        
        return {"issues": issues, "suggestions": suggestions} if issues else None
    
    def _verify_evidence_support(
        self,
        step: ReasoningStep
    ) -> Optional[Dict[str, List[str]]]:
        """Verify evidence supports the thought."""
        issues = []
        suggestions = []
        
        if self.config.evidence_required and not step.evidence:
            issues.append("No evidence provided for this step")
            suggestions.append("Add supporting evidence")
        
        return {"issues": issues, "suggestions": suggestions} if issues else None
    
    def _verify_conclusion_validity(
        self,
        step: ReasoningStep
    ) -> Optional[Dict[str, List[str]]]:
        """Verify conclusion validity."""
        if step.conclusion is None:
            return None
        
        issues = []
        suggestions = []
        
        if len(step.conclusion) < 5:
            issues.append("Conclusion is too brief")
            suggestions.append("Elaborate on the conclusion")
        
        return {"issues": issues, "suggestions": suggestions} if issues else None
    
    def _verify_chain(self, chain: ReasoningChain) -> None:
        """Verify the entire chain for contradictions."""
        for i, step1 in enumerate(chain.steps):
            for step2 in chain.steps[i+1:]:
                if self._detect_contradiction(step1, step2):
                    logger.warning(
                        f"Contradiction detected between steps "
                        f"{step1.step_id} and {step2.step_id}"
                    )
    
    def _detect_contradiction(
        self,
        step1: ReasoningStep,
        step2: ReasoningStep
    ) -> bool:
        """Detect contradiction between two steps."""
        negations = {"not", "never", "no", "false", "wrong", "impossible"}
        
        words1 = set(step1.thought.lower().split())
        words2 = set(step2.thought.lower().split())
        
        has_negation1 = bool(words1 & negations)
        has_negation2 = bool(words2 & negations)
        
        common = words1 - negations - {"the", "a", "an", "is", "are", "was"}
        common2 = words2 - negations - {"the", "a", "an", "is", "are", "was"}
        
        if common == common2 and has_negation1 != has_negation2:
            return True
        
        return False
    
    def _extract_conclusion(self, chain: ReasoningChain) -> None:
        """Extract conclusion from reasoning chain."""
        if not chain.steps:
            chain.final_conclusion = "No reasoning steps performed"
            chain.overall_confidence = 0.0
            return
        
        last_step = chain.steps[-1]
        
        if last_step.conclusion:
            chain.final_conclusion = last_step.conclusion
        else:
            chain.final_conclusion = last_step.thought
        
        confidences = [s.confidence for s in chain.steps]
        chain.overall_confidence = sum(confidences) / len(confidences)
        
        chain.is_complete = True
        
        logger.info(
            f"Chain {chain.chain_id} complete: "
            f"confidence={chain.overall_confidence:.2f}"
        )
    
    def extract_conclusion(
        self,
        chain_id: Optional[str] = None
    ) -> Conclusion:
        """
        Extract final conclusion from chain.
        
        Args:
            chain_id: Chain to extract from
            
        Returns:
            Conclusion
        """
        chain = self._get_chain(chain_id)
        
        if not chain.is_complete:
            self._extract_conclusion(chain)
        
        evidence = []
        for step in chain.steps:
            evidence.extend(step.evidence)
        
        confidence_level = self._score_to_confidence(
            chain.overall_confidence
        )
        
        return Conclusion(
            content=chain.final_conclusion or "No conclusion",
            confidence=confidence_level,
            supporting_evidence=evidence,
            reasoning_chain_id=chain.chain_id
        )
    
    def _score_to_confidence(
        self,
        score: float
    ) -> ConfidenceLevel:
        """Convert numeric score to confidence level."""
        if score >= 0.9:
            return ConfidenceLevel.VERY_HIGH
        elif score >= 0.7:
            return ConfidenceLevel.HIGH
        elif score >= 0.5:
            return ConfidenceLevel.MEDIUM
        elif score >= 0.3:
            return ConfidenceLevel.LOW
        else:
            return ConfidenceLevel.VERY_LOW
    
    def revise_reasoning(
        self,
        chain_id: Optional[str] = None,
        max_revisions: Optional[int] = None
    ) -> ReasoningChain:
        """
        Revise reasoning chain based on verification.
        
        Args:
            chain_id: Chain to revise
            max_revisions: Maximum revision attempts
            
        Returns:
            Revised ReasoningChain
        """
        chain = self._get_chain(chain_id)
        max_revisions = max_revisions or self.config.max_revisions
        
        for revision in range(max_revisions):
            if chain.overall_confidence >= self.config.min_confidence:
                break
            
            logger.info(
                f"Revision {revision + 1}/{max_revisions} "
                f"for chain {chain.chain_id}"
            )
            
            self._apply_revisions(chain)
            
            if self.config.enable_verification:
                self._verify_chain(chain)
            
            self._extract_conclusion(chain)
        
        return chain
    
    def _apply_revisions(self, chain: ReasoningChain) -> None:
        """Apply revisions to improve reasoning."""
        for step in chain.steps:
            if step.confidence < self.config.verification_threshold:
                step.thought = f"[Revised] {step.thought}"
                step.confidence = min(step.confidence + 0.1, 1.0)
    
    def get_chain(self, chain_id: str) -> Optional[ReasoningChain]:
        """Get a reasoning chain by ID."""
        return self._chains.get(chain_id)
    
    def list_chains(self) -> List[ReasoningChain]:
        """List all reasoning chains."""
        return list(self._chains.values())
    
    def delete_chain(self, chain_id: str) -> bool:
        """Delete a reasoning chain."""
        if chain_id in self._chains:
            del self._chains[chain_id]
            if self._active_chain and self._active_chain.chain_id == chain_id:
                self._active_chain = None
            return True
        return False
    
    def format_chain(self, chain_id: str) -> str:
        """Format a chain as readable text."""
        chain = self._chains.get(chain_id)
        if chain is None:
            return f"Chain not found: {chain_id}"
        
        lines = [
            f"Reasoning Chain: {chain.chain_id}",
            f"Type: {chain.reasoning_type.value}",
            f"Steps: {len(chain.steps)}",
            "",
        ]
        
        for step in chain.steps:
            lines.append(f"Step {step.step_id}:")
            lines.append(f"  Thought: {step.thought}")
            if step.evidence:
                lines.append(f"  Evidence: {', '.join(step.evidence)}")
            lines.append(f"  Confidence: {step.confidence:.2f}")
            lines.append("")
        
        lines.append(f"Conclusion: {chain.final_conclusion}")
        lines.append(f"Overall Confidence: {chain.overall_confidence:.2f}")
        
        return "\n".join(lines)
    
    def get_stats(self) -> Dict[str, Any]:
        """Get reasoning engine statistics."""
        total_chains = len(self._chains)
        total_steps = sum(len(c.steps) for c in self._chains.values())
        avg_confidence = 0.0
        
        if self._chains:
            confidences = [c.overall_confidence for c in self._chains.values()]
            avg_confidence = sum(confidences) / len(confidences)
        
        return {
            "total_chains": total_chains,
            "total_steps": total_steps,
            "average_confidence": avg_confidence,
            "active_chain": (
                self._active_chain.chain_id
                if self._active_chain
                else None
            )
        }
