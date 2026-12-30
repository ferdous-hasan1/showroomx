#!/usr/bin/env bash
# run.sh — Launch Falcon EV Manager on macOS / Linux
cd "$(dirname "$0")"

echo "==================================================="
echo "    FALCON EV - SHOWROOM MANAGEMENT SYSTEM"
echo "==================================================="
echo ""

# Find suitable python
if command -v python3 &>/dev/null; then
    PY_CMD="python3"
elif command -v python &>/dev/null; then
    PY_CMD="python"
else
    echo "[ERROR] Python 3 is not installed."
    echo "Please install Python 3.10+ from https://www.python.org/downloads/"
    exit 1
fi

# Check dependencies
"$PY_CMD" -c "import PyQt6, reportlab, barcode, PIL" &>/dev/null
if [ $? -ne 0 ]; then
    echo "[INFO] First-time setup: Installing required libraries..."
    "$PY_CMD" -m pip install -r requirements.txt
    if [ $? -ne 0 ]; then
        echo "[ERROR] Could not install packages. Run: pip install -r requirements.txt"
        exit 1
    fi
    echo "[OK] Setup completed!"
fi

echo "[INFO] Starting Falcon EV..."
exec "$PY_CMD" main.py "$@"
