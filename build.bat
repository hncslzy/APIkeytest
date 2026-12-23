@echo off
REM Windows 打包脚本。产出与当前机器架构匹配的 .exe 单文件程序。
REM
REM PyInstaller 不支持交叉编译：要 x86_64 包就在 x86_64 上跑本脚本，
REM 要 ARM64 包就在 ARM64 Windows（Surface RT / 骁龙 X）上跑。
REM
REM   build.bat              打包图形界面版
REM   build.bat --no-window  只打命令行版

setlocal enabledelayedexpansion
cd /d "%~dp0"

set "NO_WINDOW=0"
:parseargs
if "%~1"=="" goto parsedone
if /i "%~1"=="--no-window" (set "NO_WINDOW=1" & shift & goto parseargs)
echo 未知参数: %~1
exit /b 2
:parsedone

REM ---- 架构识别 --------------------------------------------------------
set "ARCH=x86_64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "ARCH=arm64"
if /i "%PROCESSOR_ARCHITEW6432%"=="ARM64" set "ARCH=arm64"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" (
    if /i "%PROCESSOR_ARCHITEW6432%"=="x86" set "ARCH=x86"
    else set "ARCH=x86"
)

REM ---- 选择 Python -----------------------------------------------------
set "PY=python"
where py >nul 2>&1 && set "PY=py -3"

echo ==^> 架构: %ARCH%
%PY% --version

%PY% -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo !! 当前 Python 缺少 tkinter，图形界面无法运行。 1>&2
    echo    请重新运行 Python 安装程序并勾选 tcl/tk 组件。 1>&2
    set "NO_WINDOW=1"
)

REM ---- 安装 PyInstaller ------------------------------------------------
%PY% -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo ==^> 安装 PyInstaller...
    %PY% -m pip install --upgrade pyinstaller
)

set "NAME=apikey-probe"
if "%NO_WINDOW%"=="1" set "NAME=apikey-probe-cli"

echo ==^> 清理旧产物
if exist build rmdir /s /q build
if exist %NAME%.spec del /q %NAME%.spec
if exist dist rmdir /s /q dist

set "ENTRY=main.py"
if "%NO_WINDOW%"=="1" (
    echo import sys> .build_entry.py
    echo from main import main>> .build_entry.py
    echo sys.exit^(main^(^^)>> .build_entry.py
    set "ENTRY=.build_entry.py"
)

echo ==^> 打包中...
%PY% -m PyInstaller --noconfirm --clean --onefile ^
    --name %NAME% ^
    --distpath dist ^
    --workpath build ^
    --specpath build ^
    --hidden-import tkinter ^
    --hidden-import tkinter.ttk ^
    --hidden-import tkinter.font ^
    --hidden-import tkinter.messagebox ^
    --hidden-import tkinter.filedialog ^
    --console ^
    %ENTRY%

if exist .build_entry.py del /q .build_entry.py

if not exist "dist\%NAME%.exe" (
    echo !! 打包失败 1>&2
    exit /b 1
)

if not exist "dist\apikey-probe-%ARCH%" mkdir "dist\apikey-probe-%ARCH%"
move /y "dist\%NAME%.exe" "dist\apikey-probe-%ARCH%\" >nul

echo.
echo ==^> 完成: dist\apikey-probe-%ARCH%\%NAME%.exe
echo 提示：该 exe 只能在 %ARCH% 上运行。
endlocal
