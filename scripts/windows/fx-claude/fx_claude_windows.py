"""Launch the native fx UI with an authenticated, per-process Claude Code bridge."""

import ctypes
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fx_claude_http import Bridge


PROVIDER = "claude-code"
KEY_ENV = "FX_LAB_CLAUDE_BRIDGE_KEY"
PORT_ENV = "FX_LAB_CLAUDE_PORT"
SENTINEL = "http://127.0.0.1:1/v1"


def _known_folder(folder_id):
    buffer = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, folder_id, None, 0, buffer) != 0:
        raise ValueError("Windows could not locate the user profile.")
    return Path(buffer.value)


def _profile():
    home = _known_folder(0x28)  # CSIDL_PROFILE
    override = os.environ.get("FX_HOME")
    if not override:
        return (home / ".fx").resolve()
    path = Path(override)
    if not path.is_absolute():
        raise ValueError("FX_HOME must name an absolute Windows profile directory.")
    path = path.resolve()
    if path == home or path == path.parent:
        raise ValueError("FX_HOME must name a dedicated fx profile directory.")
    return path


def _check_settings(profile):
    try:
        with (profile / "settings.json").open("rb") as stream:
            data = stream.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError
        config = json.loads(data)
        providers = config["providers"]
        connection = providers[PROVIDER]
        if (connection["base_url"] != SENTINEL
                or connection["protocol"] != "openai-chat-completions"
                or connection["auth"] != {"type": "bearer", "env": KEY_ENV}
                or connection.get("headers")
                or connection.get("fetch_models")):
            raise ValueError
        # A second provider cannot send this per-launch token as one of its
        # headers. Run this check against global settings, never project files.
        for name, provider in providers.items():
            if name != PROVIDER and KEY_ENV.casefold() in json.dumps(provider).casefold():
                raise ValueError
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError(f"Configure the local Claude Code connection in {profile / 'settings.json'} "
                         "using the fx Windows installer.") from None


def _claude():
    home = _known_folder(0x28)
    local_appdata = _known_folder(0x1C)
    candidates = [home / ".local/bin/claude.exe",
                  local_appdata / "Microsoft/WinGet/Links/claude.exe"]
    # Windows executable lookup can consult the current directory implicitly.
    # Limit lookup to absolute PATH entries; run the result by absolute name.
    cwd = Path.cwd().resolve()
    for location in os.get_exec_path():
        folder = Path(location.strip('"'))
        if folder.is_absolute() and folder.resolve() != cwd:
            candidates.append(folder / "claude.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise ValueError("Install the native Claude Code CLI, then run claude auth login in PowerShell.")


def launch(fx, args, profile, claude):
    _check_settings(profile)
    key = secrets.token_urlsafe(32)
    with Bridge(claude, key) as bridge:
        worker = bridge.serve()
        try:
            env = dict(os.environ, FX_HOME=str(profile), FX_PROVIDER=PROVIDER,
                       FX_MODEL=PROVIDER, FX_LAB_CLAUDE_BRIDGE_KEY=key,
                       FX_LAB_CLAUDE_PORT=str(bridge.server_address[1]))
            proxy_bypass = env.get("NO_PROXY", "").split(",")
            env["NO_PROXY"] = ",".join(dict.fromkeys([s for s in proxy_bypass if s] + ["127.0.0.1", "localhost"]))
            # Keep fx attached to the original console, with its normal terminal
            # size, input and UTF-8 output. It handles Ctrl+C itself.
            with subprocess.Popen([str(fx), *args], env=env) as process:
                while True:
                    try:
                        return process.wait()
                    except KeyboardInterrupt:
                        continue
        finally:
            bridge.stop()
            worker.join(2)


def main(argv):
    if len(argv) < 2 or argv[0] != "--fx":
        raise ValueError("Usage: fx_claude_windows.py --fx ABSOLUTE_FX_EXE [fx arguments]")
    fx = Path(argv[1])
    if not fx.is_absolute() or fx.suffix.lower() != ".exe" or not fx.is_file():
        raise ValueError("The fx engine must be an existing absolute .exe path.")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                 "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
                 "CLAUDE_CODE_OAUTH_TOKEN"):
        if os.environ.get(name) not in (None, "", "0", "false"):
            raise ValueError(f"{name} selects a different Claude connection. Start fx-win claude "
                             "from a PowerShell session configured for your Claude Code login.")
    return launch(fx.resolve(), argv[2:], _profile(), _claude())


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError) as error:
        print(f"fx: {error}", file=sys.stderr)
        sys.exit(1)
