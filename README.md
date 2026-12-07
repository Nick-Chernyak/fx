```text
 ⠀⠀⠀⠀⠀⠀⣠⣾⣿⣿⣿⠀⠀⠀⠀⠀⠀⠀⠀
 ⠀⠀⠀⠀⠀⢰⣿⡿⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
 ⠀⠀⠀⣠⣶⣿⣿⣷⣶⡶⣶⣶⣆⠀⠀⠀⣴⣶⣶⠆
 ⠀⠀⠀⠉⢹⣿⣿⠉⠉⠀⠘⢿⣿⣧⣀⣾⣿⡿⠃⠀
 ⠀⠀⠀⠀⣼⣿⡏⠀⠀⠀⠀⠀⠻⣿⣿⣿⠟⠀⠀⠀
 ⠀⠀⠀⢀⣿⣿⠃⠀⠀⠀⠀⢠⣦⠘⢿⣿⣷⡀⠀⠀
 ⠀⠀⠀⣸⣿⡟⠀⠀⠀⠀⣰⣿⣿⠗⠀⠻⣿⣿⣄⠀
 ⠀⠀⠀⣿⣿⠇⠀⠀⠀⠾⠿⠿⠋⠀⠀⠀⠘⠿⠿⠦
  ⠀⣸⣿⡿⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
 ⣿⣿⣿⠟⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀
```

# fx on Windows

I already pay for Claude, and I like the fx terminal. Figured I'd put the two together. This is how I start a chat from my repo in PowerShell.

```powershell
fx-win claude
```

[Install on Windows x64](scripts/windows/fx-claude/README.md) from the ZIP or build it yourself with Zig.

## Where this came from

Vercel Labs built fx, a small coding agent written in Zig. The project also ships an ACP server for editors and libfx for JavaScript. [Original fx](https://github.com/vercel-labs/fx) · [Upstream docs](https://fx.sh/docs)

zcg did the native Windows port, including the shell, credential storage, file paths and terminal scrollback. That's the version I built on. [zcg's Windows port](https://github.com/zcg/fx/tree/798f8ad3b47e48e575e357138ba7be097d931824)

## Changelog

- **Delete a saved chat.** Type `/delete` in the chat and follow the confirmation, or use `fx-win session delete <id> --yes` from PowerShell. Use `fx-win sessions` to find the ID.
- **Screenshots in Claude chats.** Take a screenshot with `Win+Shift+S` and type `/paste` in fx, or attach a file with `/image "my screenshot.png"`. Run the new installer once to turn this on for an older install.
- **Claude effort levels.** You can pick an effort like `high` in fx and it gets passed to Claude Code. If the first message failed with `unsupported provider option` on an older install, rerun the updated installer.
- **Claude Code in fx.** Claude answers through the account you're signed in to on this PC. fx keeps the chat history and handles tools and permissions. Come back to the same conversation with `fx-win claude -c`. [Claude integration](https://github.com/Nick-Chernyak/fx/commit/ac451119c0d7bd657653cbb274d5903cb8d35c6a)
- **Local help, manual updates.** Ask fx about itself and it uses the help that ships beside the EXE. This build skips the release server, even if you run `upgrade` or `update`. To update, install a newer build. [Offline help and update changes](https://github.com/Nick-Chernyak/fx/commit/fe050213fb7a758590f8e4c819c932e57eca2f40)
