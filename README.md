# Higanti Monitor File Manager

A lightweight, single-file Flask application for file management and system monitoring on your VPS or Raspberry Pi.

## Features
- **File Management**: Upload (files & folders), delete, rename, and edit files directly in the browser.
- **System Monitoring**: View CPU, Memory, Disk usage, and GPU temperature.
- **Terminal Access**: Quick link to your Raspberry Pi Connect terminal or any web-based shell.
- **Mobile Friendly**: Responsive dark-mode UI.

## Installation on Ubuntu VPS

1.  **Clone or Copy** this repository to your VPS.
    ```bash
    git clone <your-repo-url>
    cd filemanager
    ```
    *Or just upload the files using SCP or SFTP (e.g., FileZilla).*

    **Using SFTP (Recommended for Windows/Mac)**
    1.  Download [FileZilla Client](https://filezilla-project.org/) (not Server).
    2.  Host: `sftp://<YOUR_VPS_IP>`
    3.  User: `root` (or your username) and Password.
    4.  Drag and drop the `filemanager` folder to your VPS.

2.  **Run the Setup Script**
    Make sure you are in the directory containing `home.py` and `setup.sh`.
    ```bash
    chmod +x setup.sh
    ./setup.sh
    ```

    This script will:
    - Install Python dependencies.
    - Set up a virtual environment.
    - Create and start a generic `systemd` service (`higanti-monitor`).
    - Serve the app using `gunicorn` on port 5000.

3.  **Access the App**
    Open your browser and navigate to:
    `http://<YOUR_VPS_IP>:5000`

## Managing the Service

- **Check Status**: `sudo systemctl status higanti-monitor`
- **Restart**: `sudo systemctl restart higanti-monitor`
- **Stop**: `sudo systemctl stop higanti-monitor`
- **View Logs**: `sudo journalctl -u higanti-monitor -f`

## Configuration

- **Upload Folder**: By default, files are saved to a `files` directory inside the application folder. You can change this in `home.py` or by setting the `UPLOAD_FOLDER` environment variable in the systemd service file.
- **Port**: The app runs on port 5000 by default. Change the `--bind` address in `setup.sh` (or the generated service file) to use a different port.

## Note on Security
This app is designed for convenience on private networks or secured VPNs. It has **no authentication** by default. If running on a public VPS, **configure a firewall (UFW)** to restrict access to your IP only, or add basic auth (e.g., via Nginx reverse proxy).
