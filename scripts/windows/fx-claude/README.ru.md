# FX с Claude Code на Windows x64

Команда `fx-win claude` открывает FX в папке проекта. FX ведёт историю и выполняет инструменты с выбранными разрешениями. Модель отвечает через Claude Code и подписку, в которую вы вошли на этом компьютере.

## Подготовьте Claude Code и Python

В Windows 11 x64 установите нативный Claude Code и Python 3.10 или новее. Если их ещё нет, в PowerShell можно установить Claude Code и Python 3.13 через WinGet. [Установка Claude Code для Windows](https://code.claude.com/docs/en/setup#install-on-native-windows)

```powershell
winget install --id Anthropic.ClaudeCode -e
winget install --id Python.Python.3.13 -e
```

Откройте новое окно PowerShell, проверьте Python и войдите в свой аккаунт Claude. Python нужен и после установки FX.

```powershell
py -3 --version
claude auth login --claudeai
```

## Установите из готового ZIP

Распакуйте `fx-win-windows-x64.zip` целиком. Откройте PowerShell в папке, где лежат `install.py` и `fx-win.exe`, и запустите установщик.

```powershell
py -3 .\install.py --binary .\fx-win.exe
```

Установщик помещает EXE в `%USERPROFILE%\.local\bin`, рядом создаёт папку `fx-claude` с адаптером и локальной справкой и добавляет подключение в профиль FX. По умолчанию профиль находится в `%USERPROFILE%\.fx`. Если вы уже используете собственный `FX_HOME`, добавьте к команде установки `--profile "$env:FX_HOME"`. После установки переходите к разделу «Запустите FX».

## Соберите из исходников

Для установки прямо из GitHub нужны Git для Windows, Zig **0.17.1** в `PATH` и Visual Studio Build Tools с компонентом «Разработка классических приложений на C++», включая x64 MSVC и Windows SDK. [Git для Windows](https://git-scm.com/downloads/win) · [Zig 0.17.1 для Windows x64](https://ziglang.org/download/0.17.1/zig-x86_64-windows-0.17.1.zip) · [Установка инструментов C++](https://learn.microsoft.com/en-us/cpp/build/vscpp-step-0-installation)

В PowerShell выберите каталог для исходников. `zig version` должен показать `0.17.1`.

```powershell
git clone --branch privacy/windows-local-help --single-branch https://github.com/Nick-Chernyak/fx.git fx-windows
cd fx-windows
zig version
zig build -Doptimize=ReleaseSafe
py -3 .\scripts\windows\fx-claude\install.py --binary .\zig-out\bin\fx.exe
```

## Запустите FX

Откройте PowerShell в папке своего проекта. Полный путь работает и при стандартном `PATH` нового компьютера.

```powershell
$fx = Join-Path $env:USERPROFILE '.local\bin\fx-win.exe'
& $fx claude --help
& $fx claude
```

Первая команда показывает справку об интеграции, вторая открывает чат FX. Для короткого имени `fx-win` добавьте `%USERPROFILE%\.local\bin` в пользовательскую переменную `Path` и откройте новое окно PowerShell. Продолжить предыдущий чат можно командой `fx-win claude -c`.

Сборка использует локальную справку и пропускает проверки релизов FX. Для обновления повторите установку с новым архивом или после обновления и пересборки исходников. Вход в Claude и настройки телеметрии Claude Code управляются самим Claude Code.
