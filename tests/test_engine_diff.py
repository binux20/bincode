from pathlib import Path

from bincode.agent.engine import AgentEngine


class DummyRuntime:
    pass


def test_write_file_returns_diff_meta(tmp_path: Path):
    engine = AgentEngine(
        runtime=DummyRuntime(),  # type: ignore[arg-type]
        provider=None,
        model=None,
        project_dir=str(tmp_path),
    )
    obs1, meta1 = engine._write_file("a.txt", "hello\n")
    assert "Wrote file: a.txt" in obs1
    assert meta1 is not None and "diff" in meta1

    obs2, meta2 = engine._write_file("a.txt", "hello\nworld\n")
    assert "Wrote file: a.txt" in obs2
    assert meta2 is not None
    assert "+world" in meta2["diff"]
