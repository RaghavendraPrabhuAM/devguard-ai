"""The six DevGuard agents.

from app.agents import build_agents
agents = build_agents(settings)            # llm=None when GEMINI_API_KEY is unset
results = [a.run(review_input) for a in agents.finders]
final = agents.verifier.run(review_input, all_candidate_findings)
"""

from dataclasses import dataclass

from app.agents.base import SIMULATED_MODEL, BaseAgent
from app.agents.context import Guidance, ReviewInput
from app.agents.llm import LLM, GeminiLLM, LLMError, build_llm
from app.agents.schemas import AgentRunResult, CandidateFinding, CandidateTest
from app.agents.specialists import BugAgent, PerformanceAgent, QualityAgent, SecurityAgent
from app.agents.testgen import TestGenerationAgent
from app.agents.verification import VerificationAgent
from app.core.config import Settings

FINDER_CLASSES = (BugAgent, SecurityAgent, QualityAgent, PerformanceAgent)


@dataclass
class AgentSet:
    finders: list[BaseAgent]
    tests: TestGenerationAgent
    verifier: VerificationAgent
    simulated: bool


def build_agents(settings: Settings, llm: LLM | None = None, use_llm: bool = True) -> AgentSet:
    llm = llm if llm is not None else (build_llm(settings) if use_llm else None)
    budget = settings.agent_max_code_chars
    return AgentSet(
        finders=[cls(llm, budget) for cls in FINDER_CLASSES],
        tests=TestGenerationAgent(llm, budget),
        verifier=VerificationAgent(llm),
        simulated=llm is None,
    )


__all__ = [
    "SIMULATED_MODEL",
    "AgentRunResult",
    "AgentSet",
    "BugAgent",
    "CandidateFinding",
    "CandidateTest",
    "GeminiLLM",
    "Guidance",
    "LLMError",
    "PerformanceAgent",
    "QualityAgent",
    "ReviewInput",
    "SecurityAgent",
    "TestGenerationAgent",
    "VerificationAgent",
    "build_agents",
]
