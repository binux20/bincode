from __future__ import annotations

from pathlib import Path

from bincode.agent.engine import AgentEngine


class SequencedRuntime:
    def __init__(self, outputs: list[str]) -> None:
        self.outputs = outputs
        self.idx = 0

    def chat_messages(self, **kwargs) -> str:  # type: ignore[no-untyped-def]
        _ = kwargs
        if self.idx >= len(self.outputs):
            return '{"action":"final","message":"done"}'
        value = self.outputs[self.idx]
        self.idx += 1
        return value


def test_engine_rejects_early_final_for_build_task(tmp_path: Path):
    (tmp_path / "main.py").write_text("print('x')\n", encoding="utf-8")
    runtime = SequencedRuntime(
        outputs=[
            '{"action":"final","message":"Done."}',
            '{"action":"list_files","pattern":"*.py","limit":10}',
            '{"action":"final","message":"ready"}',
        ]
    )
    engine = AgentEngine(
        runtime=runtime,  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
        max_steps=4,
    )

    result = engine.run(task="\u0441\u0434\u0435\u043b\u0430\u0439 \u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440 \u043d\u0430 python")

    assert result.steps
    # Engine now intercepts the early "final" and replaces it with a
    # recovery fallback action (list_files) instead of marking it "invalid".
    assert result.steps[0].action == "list_files"
    assert any(step.action == "list_files" for step in result.steps)


def test_engine_requires_write_before_final_for_build_task(tmp_path: Path):
    (tmp_path / "main.py").write_text("print('x')\n", encoding="utf-8")
    runtime = SequencedRuntime(
        outputs=[
            '{"action":"list_files","pattern":"*.py","limit":10}',
            '{"action":"final","message":"done"}',
            '{"action":"write_file","path":"calc.py","content":"print(2)\\n"}',
            '{"action":"final","message":"ready"}',
        ]
    )
    engine = AgentEngine(
        runtime=runtime,  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
        max_steps=6,
    )

    result = engine.run(task="\u0441\u0434\u0435\u043b\u0430\u0439 \u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440 \u043d\u0430 python")

    assert any(step.action == "write_file" for step in result.steps)
    assert result.final_message == "ready"
    assert (tmp_path / "calc.py").exists()


def test_engine_bootstraps_file_when_project_empty_and_model_finishes_early(tmp_path: Path):
    runtime = SequencedRuntime(
        outputs=[
            '{"action":"list_files","pattern":"*","limit":120}',
            '{"action":"final","message":"done"}',
            '{"action":"final","message":"ok"}',
        ]
    )
    engine = AgentEngine(
        runtime=runtime,  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
        max_steps=6,
    )

    result = engine.run(task="\u0441\u043e\u0437\u0434\u0430\u0439 \u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440 \u0441\u043a\u0440\u0438\u043f\u0442 \u043f\u0430\u0439\u0442\u043e\u043d")

    assert any(step.action == "write_file" for step in result.steps)
    assert (tmp_path / "calculator.py").exists()
