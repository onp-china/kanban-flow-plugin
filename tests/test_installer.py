from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "install.py"


def load_installer():
    spec = importlib.util.spec_from_file_location("kanban_flow_installer_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_default_hermes_home_is_platform_native(tmp_path: Path) -> None:
    installer = load_installer()
    home = tmp_path / "user"
    local_app_data = tmp_path / "Local App Data"

    assert installer.default_hermes_home("win32", {"LOCALAPPDATA": str(local_app_data)}, home) == local_app_data / "hermes"
    assert installer.default_hermes_home("darwin", {}, home) == home / ".hermes"
    assert installer.default_hermes_home("linux", {}, home) == home / ".hermes"
    assert installer.default_hermes_home("linux", {"HERMES_HOME": str(tmp_path / "custom")}, home) == tmp_path / "custom"


def test_install_copies_paired_plugin_and_preserves_runtime_data(tmp_path: Path) -> None:
    installer = load_installer()
    repo = tmp_path / "repo"
    source = repo / "src" / "kanban-flow"
    (source / "dashboard").mkdir(parents=True)
    (source / "desktop").mkdir()
    (source / "plugin.yaml").write_text("name: kanban-flow\n", encoding="utf-8")
    (source / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (source / "store.py").write_text("VALUE = 2\n", encoding="utf-8")
    (source / "dashboard" / "manifest.json").write_text("{}\n", encoding="utf-8")
    (source / "dashboard" / "plugin_api.py").write_text("VALUE = 3\n", encoding="utf-8")
    (source / "desktop" / "plugin.js").write_text("export default { id: 'kanban-flow' }\n", encoding="utf-8")

    hermes_home = tmp_path / "Hermes Home"
    runtime_data = hermes_home / "profiles" / "work" / "plugins" / "kanban-flow" / "data" / "activity.sqlite3"
    runtime_data.parent.mkdir(parents=True)
    runtime_data.write_bytes(b"keep-me")

    result = installer.install(repo_root=repo, hermes_home=hermes_home, profile="work")

    assert result["profile_home"] == hermes_home / "profiles" / "work"
    assert (result["backend"] / "plugin.yaml").is_file()
    assert (result["backend"] / "dashboard" / "plugin_api.py").is_file()
    assert not (result["backend"] / "desktop").exists()
    assert (result["desktop"] / "plugin.js").is_file()
    assert runtime_data.read_bytes() == b"keep-me"


def test_cli_installs_to_explicit_home(tmp_path: Path) -> None:
    hermes_home = tmp_path / "Hermes Home"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--hermes-home", str(hermes_home)],
        cwd=SCRIPT.parent,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert (hermes_home / "plugins" / "kanban-flow" / "plugin.yaml").is_file()
    assert (hermes_home / "desktop-plugins" / "kanban-flow" / "plugin.js").is_file()
    assert "hermes plugins enable kanban-flow" in completed.stdout


def test_install_rejects_profile_path_traversal(tmp_path: Path) -> None:
    installer = load_installer()

    with pytest.raises(ValueError, match="profile"):
        installer.install(
            repo_root=Path(__file__).resolve().parents[1],
            hermes_home=tmp_path / "hermes",
            profile="../outside",
        )
