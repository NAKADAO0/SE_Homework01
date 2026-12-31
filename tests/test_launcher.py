"""Use fake children only. Never inspect or stop the user's running services."""
from unittest.mock import Mock, patch
from pathlib import Path

import launcher


def child(returncode=None):
    process = Mock()
    process.poll.return_value = returncode
    return process


def test_busy_port_leaves_other_services_alone(tmp_path):
    with patch.object(launcher, "check_ports", side_effect=OSError("busy")), \
            patch.object(launcher.subprocess, "Popen") as spawn:
        assert launcher.main("start", tmp_path) != 0
        spawn.assert_not_called()
    assert launcher.main("stop", tmp_path) == 0


def test_failed_second_start_stops_first_child(tmp_path):
    first = child()
    with patch.object(launcher, "check_ports"), \
            patch.object(launcher.subprocess, "Popen", side_effect=[first, OSError("failed")]):
        assert launcher.main("start", tmp_path) != 0
    first.terminate.assert_called_once()
    first.wait.assert_called_once()


def test_one_child_exits_stop_its_sibling(tmp_path):
    first, second = child(1), child()
    with patch.object(launcher, "check_ports"), \
            patch.object(launcher.subprocess, "Popen", side_effect=[first, second]):
        assert launcher.main("start", tmp_path) != 0
    first.terminate.assert_not_called()
    second.terminate.assert_called_once()


def test_stop_is_scoped_to_one_project_and_start_is_exclusive(tmp_path):
    first, second = child(), child()
    local_packages = tmp_path / "build" / "site-packages"
    local_packages.mkdir(parents=True)

    def request_stop(_):
        assert launcher.main("stop", tmp_path / "another project") == 0
        assert launcher.main("start", tmp_path) != 0
        assert launcher.main("stop", tmp_path) == 0

    with patch.object(launcher, "check_ports"), \
            patch.object(launcher.subprocess, "Popen", side_effect=[first, second]) as spawn, \
            patch.object(launcher.time, "sleep", side_effect=request_stop):
        assert launcher.main("start", tmp_path) == 0
    assert spawn.call_count == 2
    for call in spawn.call_args_list:
        assert Path(call.kwargs["cwd"]) == tmp_path
        assert str(local_packages) in call.kwargs["env"]["PYTHONPATH"]
        assert "--reload" not in call.args[0]
        assert "127.0.0.1" in call.args[0]
    for process in [first, second]:
        process.terminate.assert_called_once()
    assert launcher.main("stop", tmp_path) == 0
