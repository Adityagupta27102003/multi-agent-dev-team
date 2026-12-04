# Multi-Agent Dev Team

![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![LangGraph](https://img.shields.io/badge/LangGraph-1.x-1C3C3C) ![Claude](https://img.shields.io/badge/LLM-Claude-D97757) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

A team of AI agents that takes a feature request and delivers **working, tested Python code**. An **architect** writes the spec, a **coder** implements it with tests, a **tester** actually runs the test suite in a sandbox, and a **reviewer** checks the code against the acceptance criteria. Failures and review comments go back to the coder until the work passes. A **human approval gate** can be added before anything is written to disk.

Example output:

```text
$ python -m devteam "Build a library for parsing and evaluating arithmetic expressions with + - * / and parentheses" --human

> architect: 3 modules planned
> coder (iteration 1): Implemented tokenizer, recursive-descent parser and evaluator with tests
> tester: FAILED
> coder (iteration 2): Fixed operator precedence for unary minus
> tester: PASSED
> reviewer: 1 issue(s)
> coder (iteration 3): Raise ZeroDivisionError with a clear message
> tester: PASSED
> reviewer: approved
╭──────────── Ready for your review ────────────╮
│ Files: calc/parser.py, calc/tokenizer.py, ... │
╰───────────────────────────────────────────────╯
Approve? Press Enter to approve, or type feedback for the team:
```

## Architecture

```mermaid
flowchart TD
    T([task]) --> A[architect<br/><i>spec + acceptance criteria</i>]
    A --> C[coder<br/><i>full files + tests</i>]
    C --> X[tester<br/><i>pytest in sandbox, no LLM</i>]
    X -->|fail| C
    X -->|pass| R[reviewer]
    R -->|changes requested| C
    R -->|approved| H{{human gate<br/><i>interrupt</i>}}
    H -->|feedback| C
    H -->|approve| F[finalize → write files]
    X & R -.->|iteration limit| F
```

## What this project demonstrates

| Concept | Where |
|---|---|
| **Multi-agent orchestration** with role-specialized prompts | `graph.py`, `prompts.py` |
| **Deterministic verification inside an agent loop**: the tester is plain code, not an LLM, so "tests pass" is a fact, not an opinion | `tester_node`, `sandbox.py` |
| **Human-in-the-loop** with LangGraph `interrupt()` + `Command(resume=...)` and a checkpointer | `human_gate`, `__main__.py` |
| **Structured outputs**: every agent returns a validated Pydantic object (Spec, CodeBundle, Review) | `graph.py` |
| **Sandboxing untrusted LLM code**: Docker with `--network none` and memory/CPU caps, plus path-traversal checks on every file the model writes | `sandbox.py`, `Dockerfile.sandbox` |
| **Bounded loops**: an iteration limit guarantees termination | routing functions |

## Quickstart

```bash
git clone <this-repo> && cd multi-agent-dev-team
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # add your ANTHROPIC_API_KEY

# Recommended: run generated code in an isolated container
docker build -t devteam-sandbox -f Dockerfile.sandbox .
export DEVTEAM_SANDBOX=docker     # PowerShell: $env:DEVTEAM_SANDBOX="docker"

python -m devteam "Build a CLI todo app that stores tasks in a JSON file" --out generated --human
```

> **Security note:** without `DEVTEAM_SANDBOX=docker`, generated tests run as a local subprocess with a stripped environment and a timeout. That is convenient but **not** a security boundary, so use Docker for anything you wouldn't run yourself.

| Option | Default | |
|---|---|---|
| `--out` | `generated/` | Where the final project is written |
| `--max-iterations` | 4 | Max coder iterations before stopping |
| `--human` | off | Pause for your approval or feedback before finishing |

## Tests

```bash
pytest
```

The tests use fake LLMs but run the **real** tester. They check that the team fixes a genuinely failing test suite, respects the iteration limit, and loops back when a human gives feedback.

## Ideas to extend

- Run the reviewer and a security-auditor agent in parallel
- Add a linter/type-checker (ruff, mypy) as another deterministic gate
- Let the coder emit diffs instead of whole files for large projects

## License

MIT
