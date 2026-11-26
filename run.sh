#!/usr/bin/env bash
set -e

# Change directory to the script's location
cd "$(dirname "$0")"

echo "========================================================"
echo "  Claim Assistant: Automatic Setup & Launcher"
echo "========================================================"
echo ""

# 1. Check Python installation
if command -v python3 >/dev/null 2>&1; then
    PYTHON_CMD="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_CMD="python"
else
    echo "[ERROR] Python 3 is not installed or not in PATH."
    echo "Please install Python 3.10+ (e.g. sudo apt install python3 python3-venv)."
    exit 1
fi

echo "Using Python: $($PYTHON_CMD --version)"

# 2. Check and Create Virtual Environment
if [ ! -f "venv/bin/activate" ]; then
    echo "[1/5] Creating virtual environment (venv)..."
    $PYTHON_CMD -m venv venv || {
        echo "[ERROR] Failed to create virtual environment."
        echo "If on Ubuntu/Debian, run: sudo apt install python3-venv"
        exit 1
    }
    echo "Virtual environment created successfully."
else
    echo "[1/5] Existing virtual environment found."
fi

# 3. Activate Virtual Environment
echo "[2/5] Activating virtual environment..."
source venv/bin/activate

# If CLI mode or flags were passed, run claim.py directly in terminal
if [ "$1" = "--cli" ] || [ "$1" = "-c" ]; then
    shift
    exec python claim.py "$@"
elif [ -n "$1" ]; then
    exec python claim.py "$@"
fi

# 4. Install / Update Dependencies
echo "[3/5] Checking and installing dependencies..."
pip install -q --upgrade pip || true
pip install -r requirements.txt

# 5. Ensure .env exists and load custom model paths
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    echo "Copying .env.example to .env ..."
    cp .env.example .env
fi

OLLAMA_MODEL="qwen2.5:3b"
if [ -f ".env" ]; then
    # Read OLLAMA_MODELS or OLLAMA_MODEL from .env if defined
    ENV_MODELS=$(grep -E "^OLLAMA_MODELS=" .env | cut -d'=' -f2- | tr -d '"' | tr -d "'" || true)
    if [ -n "$ENV_MODELS" ]; then
        export OLLAMA_MODELS="$ENV_MODELS"
        echo "[INFO] Using custom models directory: $OLLAMA_MODELS"
    fi
    ENV_MODEL=$(grep -E "^OLLAMA_MODEL=" .env | cut -d'=' -f2- | tr -d '"' | tr -d "'" || true)
    if [ -n "$ENV_MODEL" ]; then
        OLLAMA_MODEL="$ENV_MODEL"
    fi
fi

# 6. Check Ollama Installation & Setup
echo "[4/5] Checking Ollama LLM Engine..."
if ! command -v ollama >/dev/null 2>&1; then
    echo ""
    echo "--------------------------------------------------------"
    echo "  Ollama is not installed on this system."
    echo "  Options:"
    echo "    [1] Install Ollama automatically (curl -fsSL https://ollama.com/install.sh | sh)"
    echo "    [2] Skip (Use built-in Fast Offline Rule Engine - 0 MB download)"
    echo "--------------------------------------------------------"
    read -r -p "Select option [1/2, default 1]: " OLLAMA_CHOICE
    OLLAMA_CHOICE=${OLLAMA_CHOICE:-1}

    if [ "$OLLAMA_CHOICE" = "1" ]; then
        echo "Installing Ollama..."
        curl -fsSL https://ollama.com/install.sh | sh || {
            echo "[WARNING] Automated Ollama installation failed. Falling back to offline rule engine."
        }
    else
        echo "[INFO] Skipping Ollama install. Using fast built-in offline rule engine."
    fi
fi

# If Ollama is now available, check service and model
if command -v ollama >/dev/null 2>&1; then
    # Check if Ollama service is running
    if ! curl -s http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        echo "Starting Ollama background service..."
        nohup ollama serve >/dev/null 2>&1 &
        sleep 3
    fi

    # Check if model exists
    if ollama list 2>/dev/null | grep -q "$OLLAMA_MODEL"; then
        echo "[OK] Model '$OLLAMA_MODEL' is ready."
    else
        echo ""
        echo "--------------------------------------------------------"
        echo "  Model '$OLLAMA_MODEL' is not found in Ollama."
        echo "  Options:"
        echo "    [1] Download '$OLLAMA_MODEL' now (~1.9 GB)"
        echo "    [2] Specify a folder path where you already have models"
        echo "    [3] Skip and use Built-in Fast Offline Rule Engine"
        echo "--------------------------------------------------------"
        read -r -p "Select option [1-3, default 1]: " MODEL_CHOICE
        MODEL_CHOICE=${MODEL_CHOICE:-1}

        if [ "$MODEL_CHOICE" = "1" ]; then
            echo "Pulling model '$OLLAMA_MODEL'..."
            ollama pull "$OLLAMA_MODEL"
        elif [ "$MODEL_CHOICE" = "2" ]; then
            read -r -p "Enter the directory path containing your models: " CUSTOM_PATH
            if [ -d "$CUSTOM_PATH" ]; then
                export OLLAMA_MODELS="$CUSTOM_PATH"
                echo "OLLAMA_MODELS=$CUSTOM_PATH" >> .env
                echo "Saved custom path to .env. Restarting Ollama service..."
                pkill ollama || true
                nohup ollama serve >/dev/null 2>&1 &
                sleep 3
            else
                echo "[WARNING] Directory not found. Using offline rule engine."
            fi
        else
            echo "[INFO] Continuing with built-in fast offline rule engine."
        fi
    fi
fi

# 7. Open Browser & Launch Web Assistant
echo ""
echo "[5/5] Starting Web Assistant and opening your browser..."
echo "Local URL: http://localhost:8501"
echo "Press Ctrl+C anytime to stop."
echo ""

# Attempt to open browser in background after 2 seconds
(
    sleep 2
    if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "http://localhost:8501" >/dev/null 2>&1 || true
    elif command -v open >/dev/null 2>&1; then
        open "http://localhost:8501" >/dev/null 2>&1 || true
    fi
) &

# Run Streamlit
streamlit run src/dashboard.py --server.headless false
