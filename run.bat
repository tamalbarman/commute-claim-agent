@echo off
setlocal enabledelayedexpansion
title Commute & Broadband Claim Assistant

echo ========================================================
echo   Claim Assistant: Automatic Setup & Launcher
echo ========================================================
echo.

:: 1. Check Python installation
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python is not installed or not in your PATH.
    echo Please install Python 3.10 or higher from https://python.org
    echo Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

:: 2. Check and Create Virtual Environment
if not exist "venv\Scripts\activate.bat" (
    echo [1/5] Creating virtual environment (venv)...
    python -m venv venv
    if %ERRORLEVEL% NEQ 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo Virtual environment created successfully.
) else (
    echo [1/5] Existing virtual environment found.
)

:: 3. Activate Virtual Environment
echo [2/5] Activating virtual environment...
call venv\Scripts\activate.bat

:: If CLI mode or flags were passed, run claim.py directly in terminal
if not "%~1"=="" (
    python claim.py %*
    exit /b %ERRORLEVEL%
)

:: 4. Install / Update Dependencies
echo [3/5] Checking and installing required packages...
python -m pip install --upgrade pip >nul 2>&1
pip install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
    echo [WARNING] Package installation encountered issues. Attempting to continue...
)

:: 5. Ensure .env exists and load custom model settings
if not exist ".env" (
    if exist ".env.example" (
        echo Copying .env.example to .env ...
        copy .env.example .env >nul
    )
)

:: Read OLLAMA_MODELS and OLLAMA_MODEL from .env if present
set "OLLAMA_MODEL=qwen2.5:3b"
if exist ".env" (
    for /f "usebackq tokens=1,2 delims==" %%A in (".env") do (
        set "KEY=%%A"
        set "VAL=%%B"
        if "!KEY!"=="OLLAMA_MODELS" (
            if not "!VAL!"=="" set "OLLAMA_MODELS=!VAL!"
        )
        if "!KEY!"=="OLLAMA_MODEL" (
            if not "!VAL!"=="" set "OLLAMA_MODEL=!VAL!"
        )
    )
)

:: Apply custom pre-downloaded models directory if set
if defined OLLAMA_MODELS (
    echo [INFO] Using custom models directory: !OLLAMA_MODELS!
)

:: 6. Check Ollama Installation & Setup
echo [4/5] Checking Ollama LLM Engine...
set "OLLAMA_CMD="

where ollama >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    set "OLLAMA_CMD=ollama"
) else (
    if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
        set "OLLAMA_CMD=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
        set "PATH=%LOCALAPPDATA%\Programs\Ollama;!PATH!"
    )
)

if not defined OLLAMA_CMD (
    echo.
    echo --------------------------------------------------------
    echo  Ollama is not installed on this computer.
    echo  Options:
    echo    [1] Download and install Ollama automatically
    echo    [2] Skip (Use built-in Fast Offline Rule Engine - no download needed)
    echo --------------------------------------------------------
    set /p OLLAMA_CHOICE="Select option [1 or 2, default 1]: "
    if "!OLLAMA_CHOICE!"=="" set "OLLAMA_CHOICE=1"

    if "!OLLAMA_CHOICE!"=="1" (
        echo Downloading Ollama installer from https://ollama.com ...
        powershell -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; (New-Object System.Net.WebClient).DownloadFile('https://ollama.com/download/OllamaSetup.exe', '$env:TEMP\OllamaSetup.exe')"
        if exist "%TEMP%\OllamaSetup.exe" (
            echo Launching Ollama installer...
            start /wait "" "%TEMP%\OllamaSetup.exe"
            if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
                set "OLLAMA_CMD=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
                set "PATH=%LOCALAPPDATA%\Programs\Ollama;!PATH!"
                echo Ollama installed successfully!
            )
        ) else (
            echo [WARNING] Could not download Ollama installer. Falling back to offline rule engine.
        )
    ) else (
        echo [INFO] Skipping Ollama setup. Using fast built-in offline rule engine.
    )
)

:: If Ollama is available, check service and model
if defined OLLAMA_CMD (
    :: Check if Ollama serve is running
    powershell -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 1; exit 0 } catch { exit 1 }" >nul 2>&1
    if %ERRORLEVEL% NEQ 0 (
        echo Starting Ollama service in background...
        start "" /B !OLLAMA_CMD! serve
        timeout /t 3 /nobreak >nul
    )

    :: Check if model exists
    !OLLAMA_CMD! list 2>nul | findstr /i "!OLLAMA_MODEL!" >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        echo [OK] Model '!OLLAMA_MODEL!' is ready.
    ) else (
        echo.
        echo --------------------------------------------------------
        echo  Model '!OLLAMA_MODEL!' is not found in Ollama.
        echo  Options:
        echo    [1] Download '!OLLAMA_MODEL!' now (~1.9 GB)
        echo    [2] Specify a folder path where you already have models
        echo    [3] Skip and use Built-in Fast Offline Rule Engine
        echo --------------------------------------------------------
        set /p MODEL_CHOICE="Select option [1-3, default 1]: "
        if "!MODEL_CHOICE!"=="" set "MODEL_CHOICE=1"

        if "!MODEL_CHOICE!"=="1" (
            echo Pulling model '!OLLAMA_MODEL!'...
            !OLLAMA_CMD! pull !OLLAMA_MODEL!
        ) else if "!MODEL_CHOICE!"=="2" (
            set /p CUSTOM_PATH="Enter the folder path containing your models: "
            if exist "!CUSTOM_PATH!" (
                set "OLLAMA_MODELS=!CUSTOM_PATH!"
                echo OLLAMA_MODELS=!CUSTOM_PATH!>>.env
                echo Saved custom path to .env. Restarting Ollama service...
                taskkill /F /IM ollama.exe >nul 2>&1
                start "" /B !OLLAMA_CMD! serve
                timeout /t 3 /nobreak >nul
            ) else (
                echo [WARNING] Path not found. Using offline rule engine.
            )
        ) else (
            echo [INFO] Continuing with built-in fast offline rule engine.
        )
    )
)

:: 7. Launch Web Assistant & Auto-Open Browser
echo.
echo [5/5] Starting Web Assistant and opening your browser...
echo Local URL: http://localhost:8501
echo Press Ctrl+C in this window anytime to stop the server.
echo.

:: Automatically open browser after 2 seconds in background
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://localhost:8501"

:: Start Streamlit
streamlit run src/dashboard.py --server.headless false

pause
