"""LangGraph definition of the multi-agent dev team.

architect -> coder -> tester --pass--> reviewer --approve--> [human gate] -> finalize
               ^         |                 |                     |
               +--fail---+-----changes-----+------feedback-------+
"""

from __future__ import annotations

import operator
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from . import prompts
from .sandbox import TestResult, run_tests, safe_relpath, write_files

# ---------------------------------------------------------------- schemas


class ModuleSpec(BaseModel):
    path: str
    responsibility: str


class Spec(BaseModel):
    summary: str
    modules: list[ModuleSpec]
    acceptance_criteria: list[str]


class SourceFile(BaseModel):
    path: str = Field(description="Relative POSIX path, e.g. app/core.py")
    content: str = Field(description="Complete file content")


class CodeBundle(BaseModel):
    files: list[SourceFile]
    notes: str = Field(description="One or two sentences on what changed and why")


class Review(BaseModel):
    approved: bool
    issues: list[str] = Field(default_factory=list)


class DevState(TypedDict, total=False):
    task: str
    spec: dict
    files: dict[str, str]
    feedback: str  # what the coder must address next (test failures / review / human)
    tests_passed: bool
    test_output: str
    review: dict
    iteration: int
    status: str
    log: Annotated[list[str], operator.add]


# ---------------------------------------------------------------- helpers


def render_spec(spec: dict) -> str:
    modules = "\n".join(f"- {m['path']}: {m['responsibility']}" for m in spec["modules"])
    criteria = "\n".join(f"- {c}" for c in spec["acceptance_criteria"])
    return f"{spec['summary']}\n\nModules:\n{modules}\n\nAcceptance criteria:\n{criteria}"


def render_files(files: dict[str, str]) -> str:
    return "\n\n".join(f"=== {path} ===\n{content}" for path, content in sorted(files.items()))


# ---------------------------------------------------------------- graph


def build_graph(
    *,
    architect: Runnable,
    coder: Runnable,
    reviewer: Runnable,
    max_iterations: int = 4,
    human_review: bool = False,
    out_dir: Path | None = None,
    checkpointer=None,
    test_runner=run_tests,
):
    def architect_node(state: DevState) -> dict:
        spec: Spec = architect.invoke([SystemMessage(prompts.ARCHITECT), HumanMessage(state["task"])])
        return {"spec": spec.model_dump(), "files": {}, "iteration": 0, "log": [f"architect: {len(spec.modules)} modules planned"]}

    def coder_node(state: DevState) -> dict:
        parts = [f"Task: {state['task']}", f"Spec:\n{render_spec(state['spec'])}"]
        if state.get("files"):
            parts.append(f"Current files:\n{render_files(state['files'])}")
        if state.get("feedback"):
            parts.append(f"Fix the following:\n{state['feedback']}")
        bundle: CodeBundle = coder.invoke([SystemMessage(prompts.CODER), HumanMessage("\n\n".join(parts))])
        files = dict(state.get("files") or {})
        for f in bundle.files:
            files[safe_relpath(f.path)] = f.content
        it = state.get("iteration", 0) + 1
        return {"files": files, "iteration": it, "feedback": "", "log": [f"coder (iteration {it}): {bundle.notes}"]}

    def tester_node(state: DevState) -> dict:
        result: TestResult = test_runner(state["files"])
        update: dict = {"tests_passed": result.passed, "test_output": result.output}
        update["log"] = [f"tester: {'PASSED' if result.passed else 'FAILED'}"]
        if not result.passed:
            update["feedback"] = f"The test suite failed:\n{result.output}"
        return update

    def reviewer_node(state: DevState) -> dict:
        review: Review = reviewer.invoke(
            [
                SystemMessage(prompts.REVIEWER),
                HumanMessage(
                    f"Spec:\n{render_spec(state['spec'])}\n\nFiles:\n{render_files(state['files'])}\n\n"
                    f"Test output:\n{state['test_output']}"
                ),
            ]
        )
        update: dict = {"review": review.model_dump()}
        if review.approved:
            update["log"] = ["reviewer: approved"]
        else:
            update["feedback"] = "Code review issues:\n" + "\n".join(f"- {i}" for i in review.issues)
            update["log"] = [f"reviewer: {len(review.issues)} issue(s)"]
        return update

    def human_gate(state: DevState) -> dict:
        # Pauses the graph; the CLI shows the result and resumes with Command(resume=...).
        decision = interrupt({"files": sorted(state["files"]), "test_output": state["test_output"], "review": state["review"]})
        if isinstance(decision, str) and decision.strip().lower() in {"", "y", "yes", "approve"}:
            return {"log": ["human: approved"]}
        return {"feedback": f"Feedback from the human reviewer:\n{decision}", "log": ["human: requested changes"]}

    def finalize(state: DevState) -> dict:
        approved = state.get("tests_passed") and state.get("review", {}).get("approved") and not state.get("feedback")
        status = "approved" if approved else f"stopped after {state.get('iteration', 0)} iterations (not approved)"
        if out_dir is not None and state.get("files"):
            write_files(out_dir, state["files"])
        return {"status": status, "log": [f"finalize: {status}"]}

    # ---- routing

    def after_tests(state: DevState) -> Literal["reviewer", "coder", "finalize"]:
        if state["tests_passed"]:
            return "reviewer"
        return "coder" if state["iteration"] < max_iterations else "finalize"

    def after_review(state: DevState) -> Literal["human_gate", "coder", "finalize"]:
        if state["review"]["approved"]:
            return "human_gate" if human_review else "finalize"
        return "coder" if state["iteration"] < max_iterations else "finalize"

    def after_human(state: DevState) -> Literal["coder", "finalize"]:
        return "coder" if state.get("feedback") and state["iteration"] < max_iterations else "finalize"

    g = StateGraph(DevState)
    g.add_node("architect", architect_node)
    g.add_node("coder", coder_node)
    g.add_node("tester", tester_node)
    g.add_node("reviewer", reviewer_node)
    g.add_node("human_gate", human_gate)
    g.add_node("finalize", finalize)
    g.add_edge(START, "architect")
    g.add_edge("architect", "coder")
    g.add_edge("coder", "tester")
    g.add_conditional_edges("tester", after_tests)
    g.add_conditional_edges("reviewer", after_review)
    g.add_conditional_edges("human_gate", after_human)
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def default_graph(**kwargs):
    from .llm import get_llm

    return build_graph(
        architect=get_llm(effort="high").with_structured_output(Spec, method="json_schema"),
        # The coder writes whole files, so give it plenty of output room.
        coder=get_llm(effort="high", max_tokens=20000).with_structured_output(CodeBundle, method="json_schema"),
        reviewer=get_llm(effort="medium").with_structured_output(Review, method="json_schema"),
        **kwargs,
    )
