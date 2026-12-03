"""Offline tests with fake LLMs. The tester node runs real pytest on the generated code."""

from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from devteam.graph import CodeBundle, ModuleSpec, Review, SourceFile, Spec, build_graph
from devteam.sandbox import UnsafePathError, run_tests, safe_relpath

SPEC = Spec(summary="add numbers", modules=[ModuleSpec(path="calc/core.py", responsibility="add")], acceptance_criteria=["add(2,3)==5"])
TEST = "from calc.core import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
BUGGY = {"calc/__init__.py": "", "calc/core.py": "def add(a, b):\n    return a - b\n", "tests/test_core.py": TEST}
FIXED = {"calc/core.py": "def add(a, b):\n    return a + b\n"}


def fake_coder():
    calls = []

    def coder(messages):
        calls.append(messages[-1].content)
        files = BUGGY if len(calls) == 1 else FIXED
        return CodeBundle(files=[SourceFile(path=p, content=c) for p, c in files.items()], notes=f"attempt {len(calls)}")

    return RunnableLambda(coder), calls


def make(tmp_path, **kw):
    coder, calls = fake_coder()
    graph = build_graph(
        architect=RunnableLambda(lambda _: SPEC),
        coder=coder,
        reviewer=RunnableLambda(lambda _: Review(approved=True)),
        out_dir=tmp_path,
        **kw,
    )
    return graph, calls


def test_fixes_failing_tests_then_gets_approved(tmp_path: Path):
    graph, calls = make(tmp_path)
    out = graph.invoke({"task": "build a calculator"})
    assert out["status"] == "approved"
    assert out["iteration"] == 2
    assert "The test suite failed" in calls[1]  # coder saw the real pytest failure
    assert (tmp_path / "calc" / "core.py").read_text() == FIXED["calc/core.py"]


def test_stops_at_iteration_limit(tmp_path: Path):
    graph, _ = make(tmp_path, max_iterations=1)
    out = graph.invoke({"task": "build a calculator"})
    assert out["status"].startswith("stopped after 1")


def test_human_gate_feedback_loops_back_to_coder(tmp_path: Path):
    graph, calls = make(tmp_path, human_review=True, checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}
    graph.invoke({"task": "build a calculator"}, cfg)
    assert graph.get_state(cfg).next == ("human_gate",)
    graph.invoke(Command(resume="please add a docstring"), cfg)
    assert "please add a docstring" in calls[-1]
    out = graph.invoke(Command(resume=""), cfg)
    assert out["status"] == "approved"


def test_safe_relpath_rejects_escapes():
    assert safe_relpath("app\\core.py") == "app/core.py"
    for bad in ["../evil.py", "/etc/passwd", "C:/x.py", ""]:
        with pytest.raises(UnsafePathError):
            safe_relpath(bad)


def test_no_tests_is_a_failure():
    result = run_tests({"app.py": "x = 1\n"})
    assert not result.passed
    assert "No tests were collected" in result.output
