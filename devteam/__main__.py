"""CLI: python -m devteam "Build a ..." [--out generated] [--max-iterations 4] [--human]"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from rich.console import Console
from rich.panel import Panel

from .graph import default_graph


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Multi-agent dev team: architect, coder, tester, reviewer")
    parser.add_argument("task", help="What to build")
    parser.add_argument("--out", type=Path, default=Path("generated"))
    parser.add_argument("--max-iterations", type=int, default=4)
    parser.add_argument("--human", action="store_true", help="Ask for your approval before finishing")
    args = parser.parse_args()

    console = Console()
    graph = default_graph(
        max_iterations=args.max_iterations, human_review=args.human, out_dir=args.out, checkpointer=InMemorySaver()
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    payload: object = {"task": args.task}

    while True:
        interrupted = None
        for update in graph.stream(payload, config, stream_mode="updates"):
            for node, data in update.items():
                if node == "__interrupt__":
                    interrupted = data[0].value
                    continue
                for line in (data or {}).get("log", []):
                    console.print(f"[bold cyan]>[/] {line}")
        if interrupted is None:
            break
        console.print(
            Panel(
                "Files:\n" + "\n".join(f"  {f}" for f in interrupted["files"]) + f"\n\nTests:\n{interrupted['test_output'][-1500:]}",
                title="Ready for your review",
            )
        )
        answer = console.input("Approve? Press Enter to approve, or type feedback for the team: ")
        payload = Command(resume=answer)

    state = graph.get_state(config).values
    console.rule(f"Result: {state.get('status')}")
    console.print(f"Files written to [bold]{args.out.resolve()}[/]")
    return 0 if state.get("status") == "approved" else 1


if __name__ == "__main__":
    sys.exit(main())
