from bincode.agent.policy import CommandPolicy


def test_policy_safe_command():
    decision = CommandPolicy.classify("git status")
    assert decision.level == "safe"


def test_policy_confirm_command():
    decision = CommandPolicy.classify("rm -rf build")
    assert decision.level == "confirm"


def test_policy_blocked_command():
    decision = CommandPolicy.classify("shutdown /s /t 0")
    assert decision.level == "blocked"


def test_policy_python_and_py_safe():
    assert CommandPolicy.classify("python script.py").level == "safe"
    assert CommandPolicy.classify("py script.py").level == "safe"


def test_policy_git_push_needs_confirm():
    assert CommandPolicy.classify("git push origin main").level == "confirm"
