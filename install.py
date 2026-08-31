from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Mapping


def default_hermes_home(platform: str, env: Mapping[str, str], home: Path) -> Path:
    configured = env.get("HERMES_HOME")
    if configured:
        return Path(configured).expanduser()
    if platform == "win32" and env.get("LOCALAPPDATA"):
        return Path(env["LOCALAPPDATA"]) / "hermes"
    return Path(home) / ".hermes"


def install(*, repo_root: Path, hermes_home: Path, profile: str = "default") -> dict[str, Path]:
    posix_profile = PurePosixPath(profile)
    windows_profile = PureWindowsPath(profile)
    if (
        not profile
        or profile in {".", ".."}
        or posix_profile.is_absolute()
        or windows_profile.is_absolute()
        or len(posix_profile.parts) != 1
        or len(windows_profile.parts) != 1
    ):
        raise ValueError("profile must be a single profile name, not a path")

    source = Path(repo_root) / "src" / "kanban-flow"
    profile_home = Path(hermes_home) if profile == "default" else Path(hermes_home) / "profiles" / profile
    backend = profile_home / "plugins" / "kanban-flow"
    desktop = profile_home / "desktop-plugins" / "kanban-flow"
    dashboard = backend / "dashboard"
    dashboard.mkdir(parents=True, exist_ok=True)
    desktop.mkdir(parents=True, exist_ok=True)
    for filename in ("plugin.yaml", "__init__.py", "store.py"):
        shutil.copy2(source / filename, backend / filename)
    for filename in ("manifest.json", "plugin_api.py"):
        shutil.copy2(source / "dashboard" / filename, dashboard / filename)
    shutil.copy2(source / "desktop" / "plugin.js", desktop / "plugin.js")
    return {"profile_home": profile_home, "backend": backend, "desktop": desktop}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install the paired Kanban Flow plugin.")
    parser.add_argument("--hermes-home", type=Path, help="Hermes home directory")
    parser.add_argument("--profile", default="default", help="Hermes profile name")
    args = parser.parse_args(argv)
    hermes_home = args.hermes_home or default_hermes_home(sys.platform, os.environ, Path.home())
    result = install(
        repo_root=Path(__file__).resolve().parent,
        hermes_home=hermes_home,
        profile=args.profile,
    )
    print(f"Backend installed: {result['backend']}")
    print(f"Desktop plugin installed: {result['desktop']}")
    print("Enable backend: hermes plugins enable kanban-flow --no-allow-tool-override")
    print("Then fully quit/reopen Hermes Desktop and enable Kanban Flow in Settings -> Plugins.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
