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


def test_engine_uses_list_files_fallback_on_invalid_first_step(tmp_path: Path):
    (tmp_path / "main.py").write_text("print('x')\n", encoding="utf-8")
    runtime = SequencedRuntime(outputs=["hello plain text"])
    engine = AgentEngine(
        runtime=runtime,  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
        max_steps=1,
    )

    result = engine.run(task="\u0441\u0434\u0435\u043b\u0430\u0439 \u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440 \u043d\u0430 python")

    assert result.steps
    assert result.steps[0].action == "list_files"
    assert "main.py" in result.steps[0].observation


def test_engine_returns_plain_text_for_non_coding_invalid_output(tmp_path: Path):
    runtime = SequencedRuntime(outputs=["\u041f\u0440\u0438\u0432\u0435\u0442! \u041a\u0430\u043a \u0434\u0435\u043b\u0430?"])
    engine = AgentEngine(
        runtime=runtime,  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
        max_steps=2,
    )

    result = engine.run(task="\u043f\u0440\u0438\u0432\u0435\u0442")

    assert result.final_message.startswith("\u041f\u0440\u0438\u0432\u0435\u0442")
    assert result.steps
    assert result.steps[0].action == "final"
