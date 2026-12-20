"""Test Generation agent: proposes tests for changed functions. The code it writes is shown to
humans and NEVER executed by DevGuard (it could contain anything the PR author steered it to)."""

import time

from app.agents.base import SIMULATED_MODEL, BaseAgent
from app.agents.context import ReviewInput, code_section
from app.agents.llm import LLMError
from app.agents.schemas import AgentRunResult, CandidateTest, LLMTestSuggestions
from app.models.enums import FindingCategory


class TestGenerationAgent(BaseAgent):
    __test__ = False
    name = "tests"
    category = FindingCategory.quality  # unused: this agent returns tests, not findings
    output_schema = LLMTestSuggestions
    max_tests = 8
    focus = """Your specialty: TESTS for the changed functions.
For each important changed function, write focused unit tests: the normal case, edge cases
(empty input, None, boundaries, large values), and error paths. Use pytest for Python and
jest/vitest for JavaScript/TypeScript. Import the function from its module path. Mock
databases, network and the filesystem. Each test must be self-contained and readable.
Do not write tests for functions that were not changed."""

    def build_prompt(self, inp: ReviewInput) -> str:
        sigs = []
        for s in inp.static.structures:
            for fn in s.functions:
                if fn.changed:
                    sigs.append(
                        f"- {s.path}: {fn.name}({', '.join(fn.params)}) "
                        f"lines {fn.start_line}-{fn.end_line}"
                    )
        return (
            "Changed functions:\n"
            + ("\n".join(sigs) or "(none)")
            + "\n\nCode:\n"
            + code_section(inp, self.max_code_chars)
        )

    def run(self, inp: ReviewInput) -> AgentRunResult:
        started = time.monotonic()
        if not any(fn.changed for s in inp.static.structures for fn in s.functions):
            return AgentRunResult(agent=self.name, status="skipped", model="none")
        if self.llm is None:
            tests = self.heuristic_tests(inp)
            return AgentRunResult(
                agent=self.name,
                status="succeeded",
                model=SIMULATED_MODEL,
                tests=tests,
                attempts=1,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        try:
            resp = self.llm.generate(
                system=self.system_prompt(inp),
                prompt=self.full_prompt(inp),
                schema=LLMTestSuggestions,
                agent=self.name,
            )
        except LLMError as exc:
            return AgentRunResult(
                agent=self.name, status="failed", model=self.llm.model, error=str(exc)[:500]
            )
        tests = []
        for t in resp.parsed.tests:
            path = self.source_path(inp, t.file_path, t.target_function)
            if path and t.test_code.strip():
                tests.append(
                    CandidateTest(
                        file_path=path,
                        target_function=t.target_function or None,
                        description=t.description[:2000],
                        test_code=t.test_code[:8000],
                        framework=t.framework,
                    )
                )
        tests = tests[: self.max_tests]
        return AgentRunResult(
            agent=self.name,
            status="succeeded",
            model=resp.model,
            tests=tests,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            attempts=resp.attempts,
            latency_ms=int((time.monotonic() - started) * 1000),
            dropped=len(resp.parsed.tests) - len(tests),
        )

    @staticmethod
    def source_path(inp: ReviewInput, given: str, function: str | None) -> str | None:
        """Models often give the TEST file's path (tests/test_users.py) instead of the source
        file's. Map it back to a changed file, or drop the test if it matches none."""
        paths = [f.path for f in inp.files]
        if given in paths:
            return given
        for s in inp.static.structures:
            if function and any(fn.name == function and fn.changed for fn in s.functions):
                return s.path
        stem = given.rsplit("/", 1)[-1].rsplit(".", 1)[0].removeprefix("test_")
        stem = stem.removesuffix(".test").removesuffix(".spec").removesuffix("_test")
        matches = [p for p in paths if p.rsplit("/", 1)[-1].rsplit(".", 1)[0] == stem]
        return matches[0] if len(matches) == 1 else None

    def heuristic_tests(self, inp: ReviewInput) -> list[CandidateTest]:
        tests = []
        for s in inp.static.structures:
            for fn in s.functions:
                if not fn.changed or fn.name.startswith("_") or fn.name == "<anonymous>":
                    continue
                if s.language == "python":
                    module = s.path.removesuffix(".py").replace("/", ".")
                    args = ", ".join("None" for _ in fn.params if _ not in ("self", "cls"))
                    code = (
                        f"import pytest\n\nfrom {module} import {fn.name}\n\n\n"
                        f"def test_{fn.name}_handles_typical_input():\n"
                        f"    # TODO: replace with real inputs and the expected result\n"
                        f"    result = {fn.name}({args})\n    assert result is not None\n\n\n"
                        f"def test_{fn.name}_rejects_bad_input():\n"
                        f"    with pytest.raises(Exception):\n        {fn.name}({args})\n"
                    )
                    framework = "pytest"
                else:
                    module = "./" + s.path.rsplit(".", 1)[0]
                    code = (
                        f"import {{ {fn.name} }} from '{module}';\n\n"
                        f"describe('{fn.name}', () => {{\n"
                        f"  it('handles typical input', () => {{\n"
                        f"    // TODO: real inputs and expected output\n"
                        f"    expect({fn.name}).toBeDefined();\n  }});\n}});\n"
                    )
                    framework = "jest"
                tests.append(
                    CandidateTest(
                        file_path=s.path,
                        target_function=fn.name,
                        framework=framework,
                        description=f"Skeleton tests for {fn.name} (simulated: fill in real cases)",
                        test_code=code,
                    )
                )
                if len(tests) >= self.max_tests:
                    return tests
        return tests
