from pathlib import Path

from bincode.agent.engine import AgentEngine


class DummyRuntime:
    pass


def test_parse_action_tools_tag_format(tmp_path: Path):
    engine = AgentEngine(
        runtime=DummyRuntime(),  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
    )
    text = (
        "I will do this now.\n"
        "<tools>[{\"action\":\"list_files\",\"pattern\":\"*.py\",\"limit\":20}]</tools>"
    )
    action = engine._parse_action(text)
    assert action is not None
    assert action.action == "list_files"
    assert action.pattern == "*.py"
