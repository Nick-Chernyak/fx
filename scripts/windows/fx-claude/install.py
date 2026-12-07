"""Install a built Windows fx and its Claude connection for the current user."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import sys
import tempfile


MODULES = ("fx_claude_windows.py", "fx_claude_protocol.py", "fx_claude_http.py", "fx_windows_job.py")
PROVIDER = "claude-code"


def claude_connection(*, vision, include_efforts=True):
    defaults = {"context_window": 200000, "max_output_tokens": 16384,
                "supports_tool_use": True, "supports_vision": vision}
    if include_efforts:
        defaults["reasoning_efforts"] = {
            level: {"reasoning_effort": level} for level in ("low", "medium", "high", "xhigh", "max")
        }
    return {
        "protocol": "openai-chat-completions",
        "base_url": "http://127.0.0.1:1/v1",
        "auth": {"type": "bearer", "env": "FX_LAB_CLAUDE_BRIDGE_KEY"},
        "timeouts": {"first_response_ms": 240000, "stall_ms": 240000},
        "model_defaults": defaults,
        "model_metadata": {name: {} for name in (PROVIDER, "sonnet", "opus", "haiku")},
    }


CONNECTION = claude_connection(vision=True)
# Older ZIPs shipped without vision. Some users enabled it by hand before upgrading.
KNOWN_CONNECTIONS = (
    CONNECTION,
    claude_connection(vision=False),
    claude_connection(vision=False, include_efforts=False),
    claude_connection(vision=True, include_efforts=False),
)


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def previous(path):
    return path.read_bytes() if path.is_file() else None


def restore(path, original):
    if original is None:
        path.unlink(missing_ok=True)
    else:
        atomic(path, original)


def main():
    home = Path.home()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--destination", type=Path, default=home / ".local/bin/fx-win.exe")
    parser.add_argument("--profile", type=Path, default=home / ".fx")
    opt = parser.parse_args()
    if not opt.destination.is_absolute() or not opt.profile.is_absolute():
        parser.error("Use an absolute profile and installation path.")
    if not opt.binary.is_file() or opt.binary.suffix.lower() != ".exe":
        parser.error("Expected a built native Windows fx executable.")
    binary = opt.binary.read_bytes()
    if binary[:2] != b"MZ":
        parser.error("Expected a Windows PE file.")
    dest = opt.destination.resolve()
    lib = dest.parent / "fx-claude"
    lib.mkdir(parents=True, exist_ok=True)
    profile = opt.profile.resolve()
    profile.mkdir(parents=True, exist_ok=True)
    settings = profile / "settings.json"
    with (profile / "settings.lock").open("a+b") as lock, ExitStack() as rollback:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        original = previous(settings)
        config = json.loads(original) if original is not None else {}
        providers = config.setdefault("providers", {})
        models = config.setdefault("models", {})
        if PROVIDER in providers and providers[PROVIDER] not in KNOWN_CONNECTIONS:
            raise SystemExit("An existing claude-code provider has different settings. No changes were made.")
        changed = providers.get(PROVIDER) != CONNECTION or PROVIDER not in models
        providers[PROVIDER] = CONNECTION
        models.setdefault(PROVIDER, PROVIDER)
        files = []
        for name in MODULES:
            data = (Path(__file__).parent / name).read_bytes()
            compile(data, name, "exec")
            files.append((lib / name, data))
        guide = "fx-help.txt"
        files.append((lib / guide, (Path(__file__).parent / guide).read_bytes()))
        files.append((lib / "python.path", (str(Path(sys.executable).resolve()) + "\n").encode()))
        if changed:
            files.append((settings, (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()))
        files.append((dest, binary))

        for path, replacement in files:
            old = previous(path)
            if old == replacement:
                continue
            if path in (settings, dest) and old is not None:
                backups = lib / "backups"
                backups.mkdir(exist_ok=True)
                backup = backups / (path.name + "." + hashlib.sha256(old).hexdigest()[:16] + ".bak")
                if not backup.exists():
                    atomic(backup, old)
            if path == settings and old != original:
                raise RuntimeError("fx settings changed during installation.")
            atomic(path, replacement)
            rollback.callback(restore, path, old)
        rollback.pop_all()
    print(f"Installed {dest}. Run fx-win claude in a project from PowerShell.")


if __name__ == "__main__":
    main()
