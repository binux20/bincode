from pathlib import Path

from bincode.agent.session import AgentSession, SessionStore


def test_session_store_save_and_load(tmp_path: Path):
    store = SessionStore(root=tmp_path / "sessions")
    session = AgentSession(session_id="test-session", provider="onlysq")
    path = store.save(session)
    assert path.exists()

    loaded = store.load("test-session")
    assert loaded.session_id == "test-session"
    assert loaded.provider == "onlysq"


def test_session_store_list_sessions(tmp_path: Path):
    store = SessionStore(root=tmp_path / "sessions")
    store.save(AgentSession(session_id="a"))
    store.save(AgentSession(session_id="b"))
    ids = store.list_sessions()
    assert "a" in ids and "b" in ids
