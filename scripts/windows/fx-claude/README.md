# Run Claude Code in fx on Windows

Open PowerShell in a project and run `fx-win claude`. You get the fx chat, history, tools and permissions, with Claude answering through your subscription.

## Get Claude Code and Python

On Windows 11 x64, you'll need the native Claude Code CLI and Python 3.10 or newer. If you're setting up a fresh PC, WinGet can install both. [Claude Code's Windows setup guide](https://code.claude.com/docs/en/setup#install-on-native-windows)

```powershell
winget install --id Anthropic.ClaudeCode -e
winget install --id Python.Python.3.13 -e
```

Open a fresh PowerShell window. Check your Python version and sign in to Claude on this PC. Keep Python installed since fx uses it to talk to Claude Code.

```powershell
py -3 --version
claude auth login --claudeai
```

## Install from the ZIP

Download and extract the [Windows x64 ZIP](https://github.com/Nick-Chernyak/fx/releases/download/windows-claude-session-delete-1/fx-win-windows-x64.zip). Open PowerShell in the folder containing `install.py` and `fx-win.exe` and run the installer.

```powershell
py -3 .\install.py --binary .\fx-win.exe
```

Both install methods use your fx profile at `%USERPROFILE%\.fx`. If you've already set `FX_HOME`, add `--profile "$env:FX_HOME"` to the installer command. Once it's installed, skip to **Start chatting**.

## Build from source

Install Git for Windows and put Zig **0.17.1** on your `PATH`. In Visual Studio Build Tools, choose **Desktop development with C++**, including the x64 MSVC tools and Windows SDK. [Git for Windows](https://git-scm.com/downloads/win) · [Zig 0.17.1 for Windows x64](https://ziglang.org/download/0.17.1/zig-x86_64-windows-0.17.1.zip) · [Microsoft's C++ setup guide](https://learn.microsoft.com/en-us/cpp/build/vscpp-step-0-installation)

```powershell
git clone --branch privacy/windows-local-help --single-branch https://github.com/Nick-Chernyak/fx.git fx-windows
cd fx-windows
zig version
zig build -Doptimize=ReleaseSafe
py -3 .\scripts\windows\fx-claude\install.py --binary .\zig-out\bin\fx.exe
```

## Start chatting

From your project folder, these commands show the integration help and open a chat. The full path works on a fresh install.

```powershell
$fx = Join-Path $env:USERPROFILE '.local\bin\fx-win.exe'
& $fx claude --help
& $fx claude
```

If you want to type `fx-win` from anywhere, add `%USERPROFILE%\.local\bin` to your user `Path` and open a new PowerShell window. Run `fx-win claude -c` to pick up your last chat, or `fx-win claude ask "Explain this project"` for a one-off question.

Want to show Claude a screenshot? Press `Win+Shift+S`, take the shot, then type `/paste` in fx and press Enter. For a file, use `/image "my screenshot.png"` instead. When you see `[Image #1]`, type your question beside it and send.

To delete the current saved chat, type `/delete`, then enter the confirmation with its ID. fx opens a fresh chat. From PowerShell, use `fx-win sessions` to find a chat and `fx-win session delete <id> --yes` to remove it. Close that chat first if it's open in another terminal.

Deleting a chat also removes the sessions of its subagents. Forks keep their own conversations. Prompts you can recall with the Up arrow belong to the workspace's separate input history.

The offline guide lives in `fx-claude\fx-help.txt` beside the executable. This build skips fx release checks. To update, run the installer again with a newer ZIP or a fresh build.
