from bincode.cli.bridge_cmd import _provider_points_to_bridge


def test_provider_points_to_bridge_detects_local_loop():
    assert _provider_points_to_bridge("http://127.0.0.1:3210/v1", host="127.0.0.1", port=3210) is True
    assert _provider_points_to_bridge("http://localhost:3210/v1", host="127.0.0.1", port=3210) is True


def test_provider_points_to_bridge_ignores_other_hosts_or_ports():
    assert _provider_points_to_bridge("https://api.openai.com/v1", host="127.0.0.1", port=3210) is False
    assert _provider_points_to_bridge("http://127.0.0.1:9999/v1", host="127.0.0.1", port=3210) is False
