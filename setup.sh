#!/bin/bash

# Exit on error
set -e

APP_DIR=$(pwd)
VENV_DIR="$APP_DIR/venv"
SERVICE_NAME="higanti-monitor"
USER_NAME=$(whoami)

echo "🚀 Starting installation for $SERVICE_NAME..."

# Ensure we are not running as root for the file ownership parts, 
# but we need sudo for apt and systemd.
# It is best to run this script as the user who will own the app, with sudo privileges.

# If running as root (common on some VPS), warn but proceed.
if [ "$EUID" -eq 0 ]; then
  echo "⚠️  Running as root. This is okay for a VPS, but typically it is safer to run as a non-root user."
  USER_NAME="root"
fi

echo "📦 Installing system dependencies..."
sudo apt update
sudo apt install -y python3 python3-pip python3-venv

echo "🐍 Setting up Python virtual environment..."
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
    echo "Virtual environment created."
else
    echo "Virtual environment already exists."
fi

# Activate venv and install requirements
source "$VENV_DIR/bin/activate"
echo "⬇️ Installing Python dependencies..."
pip install --upgrade pip
if [ -f "requirements.txt" ]; then
    pip install -r requirements.txt
else
    echo "Warning: requirements.txt not found. Installing flask directly."
    pip install flask psutil gunicorn
fi

echo "⚙️ Creating systemd service..."

SERVICE_FILE="/etc/systemd/system/$SERVICE_NAME.service"

# Create the service file content
cat <<EOF | sudo tee "$SERVICE_FILE" > /dev/null
[Unit]
Description=Higanti Monitor Flask App
After=network.target

[Service]
User=$USER_NAME
Group=$USER_NAME
WorkingDirectory=$APP_DIR
Environment="PATH=$VENV_DIR/bin"
Environment="UPLOAD_FOLDER=$APP_DIR/files"
ExecStart=$VENV_DIR/bin/gunicorn --workers 3 --bind 0.0.0.0:5000 home:app
Restart=always

[Install]
WantedBy=multi-user.target
EOF

# Ensure upload directory exists
if [ ! -d "$APP_DIR/files" ]; then
    mkdir -p "$APP_DIR/files"
    chown $USER_NAME:$USER_NAME "$APP_DIR/files"
    echo "📁 Created upload directory at $APP_DIR/files"
fi

echo "✅ Service file created at $SERVICE_FILE"

echo "🔄 reloading systemd and starting service..."
sudo systemctl daemon-reload
sudo systemctl enable $SERVICE_NAME
sudo systemctl restart $SERVICE_NAME

echo "🎉 Installation complete!"
echo "Check status with: sudo systemctl status $SERVICE_NAME"
echo "View logs with: sudo journalctl -u $SERVICE_NAME -f"
echo "Access the app at: http://<YOUR_VPS_IP>:5000"
