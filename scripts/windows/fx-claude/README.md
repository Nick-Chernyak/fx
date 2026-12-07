# Claude Code in the Windows fx terminal

[Установка на Windows x64 с нуля (на русском)](README.ru.md)

Sign in with the native Windows Claude Code CLI. Open PowerShell in this checkout, build the Windows executable, and install it for your account using Python 3.10 or later.

```powershell
claude auth login
zig build -Doptimize=ReleaseSafe
python scripts/windows/fx-claude/install.py --binary zig-out/bin/fx.exe
```

In a project, run `fx-win claude`. Use `fx-win claude -c` to continue an fx conversation, `fx-win claude --model sonnet` to choose a model, or `fx-win claude ask "Explain this project"` for a single request.

The installer adds a connection to the user's fx settings and places the Python adapter beside the executable. It backs up any previous executable and changed settings under `fx-claude/backups`. Existing fx sessions and the WSL installation keep their own files.

Each running terminal has its own authenticated loopback listener. The adapter starts the signed-in Claude CLI in an isolated temporary directory and passes it the fx conversation and tool descriptions. fx runs requested tools under the session's permission mode. Answers appear when the model step finishes. Tools installed for Claude Code are disabled for these requests.
