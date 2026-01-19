import os
import shutil
import subprocess
import json
import time
from datetime import datetime
from flask import (
    Flask, 
    request, 
    redirect, 
    url_for, 
    flash, 
    send_from_directory, 
    render_template_string, 
    get_flashed_messages
)
from werkzeug.utils import secure_filename
import psutil

# --- CONFIGURATION ---
# IMPORTANT: Change this to your desired upload directory on your RPi
# Defaults to a 'files' directory in the application folder if not set
UPLOAD_FOLDER = os.getenv('UPLOAD_FOLDER', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'files')) 
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'zip', 'csv', 'txt', 'py', 'pt', 'pth', 'weights', 'json', 'yaml', 'sh', 'md', 'html', 'css', 'js'}
EDITABLE_EXTENSIONS = {'csv', 'txt', 'py', 'json', 'yaml', 'sh', 'md', 'conf', 'html', 'css', 'js'}

# Default URL for RPi Connect
DEFAULT_SHELL_URL = "https://connect.raspberrypi.com/devices/78606bc9-293c-4ce1-a0ca-9f2133742898/remote-shell-session"
SETTINGS_FILE = 'settings.json'

# --- FLASK SETUP ---
app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
# MAX_CONTENT_LENGTH is optional. Uncomment to limit uploads to 2GB to save RAM.
# app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024 * 1024 
app.secret_key = 'supersecretkey' 

# Ensure upload directory exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# --- STYLES (Black/Red Theme) ---
GLOBAL_STYLES = """
    body { 
        font-family: 'Inter', sans-serif; 
        background-color: #121212; 
        color: #e0e0e0; 
    }
    .container { max-width: 1200px; }
    .container-lg { max-width: 900px; }
    .container-full { max-width: 98%; margin: 0 auto; }
    .stat-card { 
        background-color: #1e1e1e; 
        border: 1px solid #444; 
    }
    .flash-success { background-color: #b91c1c; color: white; }
    .flash-error { background-color: #ef4444; color: white; }
    .header-text { color: #ef4444; }
    .secondary-text { color: #9ca3af; }
    .input-field {
        background-color: #2d2d2d;
        border-color: #555;
        color: #e0e0e0;
    }
    .input-field:focus {
        border-color: #dc2626;
        outline: none;
        ring: 2px solid #dc2626;
    }
    .btn-primary {
        background-color: #dc2626;
        color: white;
    }
    .btn-primary:hover { background-color: #b91c1c; }
    .table-header { background-color: #2a2a2a; }
    .table-row-hover:hover { background-color: #2c2c2c; }
    
    .CodeMirror {
        height: 85vh !important; 
        border: 1px solid #444;
        border-radius: 4px;
        font-size: 14px;
        font-family: 'Fira Code', 'Consolas', monospace;
    }
"""

# --- UTILITY FUNCTIONS ---

def get_saved_shell_url():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, 'r') as f:
                data = json.load(f)
                return data.get('shell_url', DEFAULT_SHELL_URL)
        except Exception:
            pass
    return DEFAULT_SHELL_URL

def save_shell_url(new_url):
    data = {'shell_url': new_url}
    try:
        with open(SETTINGS_FILE, 'w') as f:
            json.dump(data, f)
        return True
    except Exception as e:
        print(f"Error saving settings: {e}")
        return False

def allowed_file(filename):
    # Allow any file.
    # User asked for "all file types", usually implies extension independence.
    # But safeguard against empty filename was handled in the route (files[0].filename == '').
    return True

def allowed_for_edit(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in EDITABLE_EXTENSIONS

def get_gpu_temp():
    """
    Optimized thermal reading. 
    Prioritizes reading raw file (fast) over spawning shell command (slow).
    """
    try:
        if os.path.exists('/sys/class/thermal/thermal_zone0/temp'):
            with open('/sys/class/thermal/thermal_zone0/temp', 'r') as f:
                # Divide by 1000 to get degrees Celsius
                return f"{(int(f.read()) / 1000):.1f}°C"
        elif shutil.which('vcgencmd'):
            # Fallback for some OS versions
            res = subprocess.run(['vcgencmd', 'measure_temp'], capture_output=True, text=True)
            if res.returncode == 0:
                val = res.stdout.strip().replace('temp=', '').replace("'C", "")
                return f"{float(val):.1f}°C"
    except:
        pass
    return "N/A"

def bytes_to_human(size):
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    i = 0
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.1f} {units[i]}"

def get_disk_stats():
    try:
        d = psutil.disk_usage('/')
        return {
            'total': bytes_to_human(d.total),
            'used': bytes_to_human(d.used),
            'free': bytes_to_human(d.free),
            'percent': f"{d.percent:.1f}"
        }
    except:
        return {'total': 'N/A', 'used': 'N/A', 'free': 'N/A', 'percent': 'N/A'}

def get_safe_path(req_path):
    """
    Resolves a requested path to an absolute path.
    Ensures that we don't accidentally traverse way out if we didn't want to,
    but here we want to allow general navigation.
    Defaults to UPLOAD_FOLDER if empty.
    """
    if not req_path or req_path.strip() == '':
        return app.config['UPLOAD_FOLDER']
    return os.path.abspath(req_path)

def get_file_list(path):
    files = []
    if os.path.exists(path) and os.path.isdir(path):
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        st = entry.stat()
                        is_dir = entry.is_dir()
                        # If it's a file, check extension for 'editable' status
                        editable = False
                        if not is_dir:
                            editable = allowed_for_edit(entry.name)
                        
                        files.append({
                            'name': entry.name,
                            'is_dir': is_dir,
                            'size': bytes_to_human(st.st_size) if not is_dir else '-',
                            'modified': datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S'),
                            'mtime': st.st_mtime,
                            'editable': editable
                        })
                    except OSError:
                        pass # Skip files we can't access
        except OSError:
            pass
            
    # Sort: Directories first, then by Modification Time (Descending - Newest First)
    files.sort(key=lambda x: (not x['is_dir'], -x['mtime']))
    return files

# --- ROUTES ---

@app.route('/api/stats')
def api_stats():
    # interval=None ensures this is non-blocking
    return {
        'cpu': f"{psutil.cpu_percent(interval=None):.1f}",
        'mem': f"{psutil.virtual_memory().percent:.1f}",
        'gpu_temp': get_gpu_temp(),
        'disk': get_disk_stats()
    }

@app.route('/', methods=['GET', 'POST'])
def upload_file():
    current_path = get_safe_path(request.args.get('path', app.config['UPLOAD_FOLDER']))
    
    # Handle parent directory for "Go Up"
    parent_path = os.path.dirname(current_path)

    if request.method == 'POST':
        # This POST handles uploads
        target_path = get_safe_path(request.form.get('path', current_path))
        
        if 'file' not in request.files:
            flash('No file part', 'error')
            return redirect(url_for('upload_file', path=target_path))
            
        files = request.files.getlist('file')
        
        if not files or (len(files) == 1 and files[0].filename == ''):
            flash('No selected file', 'error')
            return redirect(url_for('upload_file', path=target_path))

        success_count = 0
        error_count = 0
        
        # Pre-process to identify top-level items and handle replacements
        # We need to know which top-level items are being uploaded.
        # If a top-level item exists, we delete it once.
        top_level_items = set()
        
        # We'll need the safe paths for all files to actually save them later
        # Let's compute them and store
        files_to_save = []
        
        for file in files:
            if file and allowed_file(file.filename):
                try:
                    filename = file.filename.replace('\\', '/')
                    parts = filename.split('/')
                    safe_parts = [secure_filename(part) for part in parts]
                    safe_parts = [p for p in safe_parts if p] # Remove empty
                    
                    if not safe_parts: continue
                    
                    top_level = safe_parts[0]
                    top_level_items.add(top_level)
                    
                    safe_filename = os.path.join(*safe_parts)
                    final_path = os.path.join(target_path, safe_filename)
                    files_to_save.append((file, final_path))
                except Exception:
                    error_count += 1
            else:
                 error_count += 1
                 
        # Perform replacements
        for item in top_level_items:
            full_item_path = os.path.join(target_path, item)
            if os.path.exists(full_item_path):
                try:
                    if os.path.isdir(full_item_path):
                        shutil.rmtree(full_item_path)
                    else:
                        os.remove(full_item_path)
                except Exception as e:
                    print(f"Error removing {item}: {e}")
                    # If we can't remove, we might fail to save later, but let's try
        
        # Save files
        for file, final_path in files_to_save:
            try:
                final_dir = os.path.dirname(final_path)
                if not os.path.exists(final_dir):
                    os.makedirs(final_dir, exist_ok=True)
                file.save(final_path)
                success_count += 1
            except Exception as e:
                 print(f"Error saving {final_path}: {e}")
                 error_count += 1

        if success_count > 0:
            flash(f'Uploaded {success_count} files successfully (replaced existing).', 'success')
        if error_count > 0:
            flash(f'Failed to upload {error_count} files (type or error).', 'error')
            
        return redirect(url_for('upload_file', path=target_path))

    files = get_file_list(current_path)
    
    html = '''
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Higanti Monitor</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <style>{{ styles | safe }}</style>
</head>
<body class="p-4 flex justify-center items-start min-h-screen">
    <div class="container p-8 w-full">
        <header class="mb-8 border-b border-gray-700 pb-4">
            <h1 class="text-4xl font-extrabold header-text">💾 Higanti Monitor</h1>
            <p class="secondary-text mt-2">Current Path: <span class="text-white font-mono bg-gray-800 px-2 py-1 rounded">{{ current_path }}</span></p>
        </header>

        {% with messages = get_flashed_messages(with_categories=true) %}
          {% if messages %}
            {% for category, message in messages %}
              <div class="p-4 mb-4 rounded-lg text-sm font-medium {% if category == 'success' %}flash-success{% else %}flash-error{% endif %}">
                {{ message }}
              </div>
            {% endfor %}
          {% endif %}
        {% endwith %}

        <div class="grid grid-cols-1 md:grid-cols-4 gap-4 mb-8">
            <div class="stat-card p-4 rounded-lg shadow-lg">
                <p class="text-sm font-semibold secondary-text">CPU</p>
                <p class="text-2xl font-bold text-white"><span id="cpu">--</span>%</p>
            </div>
            <div class="stat-card p-4 rounded-lg shadow-lg">
                <p class="text-sm font-semibold secondary-text">Memory</p>
                <p class="text-2xl font-bold text-white"><span id="mem">--</span>%</p>
            </div>
            <div class="stat-card p-4 rounded-lg shadow-lg">
                <p class="text-sm font-semibold secondary-text">Temp</p>
                <p class="text-2xl font-bold text-white"><span id="temp">--</span></p>
            </div>
            <div class="stat-card p-4 rounded-lg shadow-lg">
                <p class="text-sm font-semibold secondary-text">Disk</p>
                <p class="text-2xl font-bold text-white"><span id="disk-used">--</span>%</p>
            </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8 p-6 bg-[#1e1e1e] rounded-xl">
            <div>
                <h2 class="text-xl font-bold mb-3 text-gray-300">➕ Create File</h2>
                <form action="{{ url_for('create_file') }}" method="POST" class="flex space-x-2">
                    <input type="hidden" name="path" value="{{ current_path }}">
                    <input type="text" name="new_filename" placeholder="filename (e.g. test.py)" class="flex-grow p-2 rounded input-field" required>
                    <button type="submit" class="py-2 px-4 bg-yellow-600 hover:bg-yellow-700 text-white rounded">Create</button>
                </form>
            </div>
            <div>
                <h2 class="text-xl font-bold mb-3 text-gray-300">⬆️ Upload</h2>
                <div class="flex space-x-2">
                    <!-- File Upload Form -->
                    <form method="POST" enctype="multipart/form-data" class="flex-grow flex space-x-2">
                        <input type="hidden" name="path" value="{{ current_path }}">
                        <input type="file" name="file" class="flex-grow p-2 rounded input-field" multiple required>
                        <button type="submit" class="py-2 px-4 btn-primary rounded whitespace-nowrap">File(s)</button>
                    </form>
                    
                    <!-- Folder Upload Form -->
                    <form method="POST" enctype="multipart/form-data" class="flex-grow flex space-x-2">
                        <input type="hidden" name="path" value="{{ current_path }}">
                        <input type="file" name="file" class="flex-grow p-2 rounded input-field" webkitdirectory directory multiple required>
                        <button type="submit" class="py-2 px-4 bg-indigo-600 hover:bg-indigo-700 text-white rounded whitespace-nowrap">Folder</button>
                    </form>
                </div>
            </div>
        </div>

        <h2 class="text-2xl font-bold mb-4 text-gray-300">📂 Files</h2>
        <div class="bg-[#1e1e1e] rounded-xl overflow-hidden mb-8">
            <div class="p-3 bg-[#2a2a2a] flex items-center">
                <a href="{{ url_for('upload_file', path=parent_path) }}" class="text-blue-400 hover:text-blue-300 font-bold">⬆️ Go Up</a>
                <div class="flex-grow"></div>
                <button type="button" onclick="submitBulkDelete()" id="bulk-del-btn" class="hidden text-red-500 hover:text-red-400 font-bold px-3 mr-4">🗑️ Delete Selected</button>
                <button onclick="createFolder()" class="text-green-500 hover:text-green-400 font-bold px-3">+ New Folder</button>
            </div>
            <form id="bulk-delete-form" action="{{ url_for('delete_multiple_files') }}" method="POST">
                <input type="hidden" name="path" value="{{ current_path }}">
                <table class="min-w-full divide-y divide-gray-700">
                    <thead class="table-header">
                        <tr>
                            <th class="px-6 py-3 text-left w-10">
                                <input type="checkbox" id="select-all" onclick="toggleAll(this)" class="rounded bg-gray-700 border-gray-600">
                            </th>
                            <th class="px-6 py-3 text-left text-xs font-medium secondary-text uppercase">Name</th>
                            <th class="px-6 py-3 text-left text-xs font-medium secondary-text uppercase">Size</th>
                            <th class="px-6 py-3 text-left text-xs font-medium secondary-text uppercase">Modified</th>
                            <th class="px-6 py-3 text-center text-xs font-medium secondary-text uppercase">Actions</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-gray-700">
                        {% for file in files %}
                        <tr class="table-row-hover">
                            <td class="px-6 py-4 w-10">
                                <input type="checkbox" name="filenames" value="{{ file.name }}" class="file-checkbox rounded bg-gray-700 border-gray-600">
                            </td>
                            <td class="px-6 py-4 text-sm text-gray-100">
                                {% if file.is_dir %}
                                    <a href="{{ url_for('upload_file', path=current_path ~ '/' ~ file.name) }}" class="text-yellow-500 font-bold hover:underline">
                                        📁 {{ file.name }}
                                    </a>
                                {% else %}
                                    <div class="flex items-center space-x-2">
                                        <span>📄 {{ file.name }}</span>
                                        {% if file.name.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp')) %}
                                            <div class="relative group">
                                                <span class="text-xs text-gray-400 cursor-help border border-gray-600 rounded px-1">Img</span>
                                                <img src="{{ url_for('download_file', path=current_path, filename=file.name) }}" 
                                                     class="absolute top-0 left-6 h-32 w-auto max-w-none hidden group-hover:block z-50 border-2 border-white rounded shadow-xl bg-gray-900"
                                                     alt="Preview">
                                            </div>
                                        {% endif %}
                                    </div>
                                {% endif %}
                            </td>
                            <td class="px-6 py-4 text-sm secondary-text">{{ file.size }}</td>
                            <td class="px-6 py-4 text-sm secondary-text">{{ file.modified }}</td>
                            <td class="px-6 py-4 text-sm text-center space-x-2">
                                {% if not file.is_dir %}
                                    <a href="{{ url_for('download_file', path=current_path, filename=file.name) }}" class="text-blue-400">Down</a>
                                    <a href="#" onclick="rename('{{ file.name }}')" class="text-indigo-400">Ren</a>
                                    {% if file.editable %}<a href="{{ url_for('edit_file', path=current_path, filename=file.name) }}" class="text-yellow-400">Edit</a>{% endif %}
                                {% else %}
                                    <a href="#" onclick="rename('{{ file.name }}')" class="text-indigo-400">Ren</a>
                                {% endif %}
                                
                                <button type="button" class="text-red-500" onclick="deleteSingle('{{ file.name }}')">Del</button>
                            </td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </form>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <a href="{{ url_for('terminal') }}" class="py-3 px-4 bg-gray-700 hover:bg-gray-600 text-white font-bold rounded text-center">Terminal Settings & Access 💻</a>
            <form method="POST" action="{{ url_for('reboot_system') }}" onsubmit="return confirm('REBOOT?')" class="w-full">
                <button class="w-full py-3 px-4 bg-red-900 hover:bg-red-800 text-white font-bold rounded">Reboot System 🔄</button>
            </form>
        </div>
    </div>
    
    <form id="ren-form" action="{{ url_for('rename_file') }}" method="POST" style="display:none;">
        <input type="hidden" name="path" value="{{ current_path }}">
        <input type="hidden" name="old_filename" id="old-name">
        <input type="hidden" name="new_filename" id="new-name">
    </form>
    
     <form id="mkdir-form" action="{{ url_for('create_folder') }}" method="POST" style="display:none;">
        <input type="hidden" name="path" value="{{ current_path }}">
        <input type="hidden" name="folder_name" id="folder-name">
    </form>

    <script>
        function rename(old) {
            let n = prompt("New name for " + old, old);
            if(n && n !== old) {
                document.getElementById('old-name').value = old;
                document.getElementById('new-name').value = n;
                document.getElementById('ren-form').submit();
            }
        }
        function createFolder() {
            let n = prompt("Folder Name:");
            if(n) {
                document.getElementById('folder-name').value = n;
                document.getElementById('mkdir-form').submit();
            }
        }
        function toggleAll(source) {
            checkboxes = document.getElementsByName('filenames');
            for(var i=0, n=checkboxes.length;i<n;i++) {
                checkboxes[i].checked = source.checked;
            }
            toggleBulkBtn();
        }
        
        // Add listener to all checkboxes to toggle button visibility
        document.addEventListener('change', function(e) {
            if(e.target.name === 'filenames') {
                toggleBulkBtn();
            }
        });

        function toggleBulkBtn() {
            const checkboxes = document.querySelectorAll('input[name="filenames"]:checked');
            const btn = document.getElementById('bulk-del-btn');
            if(checkboxes.length > 0) {
                btn.classList.remove('hidden');
            } else {
                btn.classList.add('hidden');
            }
        }

        function submitBulkDelete() {
            if(confirm("Are you sure you want to delete selected items?")) {
                document.getElementById('bulk-delete-form').submit();
            }
        }

        function deleteSingle(name) {
            if(confirm('Delete ' + name + '?')) {
                // We create a temporary form to submit to existing single delete route
                // Or we could just use the bulk route with one item?
                // Let's stick to using the existing single delete route via a dynamic form or fetch
                // Easier: Just create a form on the fly
                var f = document.createElement('form');
                f.style.display = 'none';
                f.method = 'POST';
                f.action = "{{ url_for('delete_file') }}";
                
                var i1 = document.createElement('input');
                i1.name = 'path';
                i1.value = "{{ current_path }}";
                f.appendChild(i1);
                
                var i2 = document.createElement('input');
                i2.name = 'filename';
                i2.value = name;
                f.appendChild(i2);
                
                document.body.appendChild(f);
                f.submit();
            }
        }

        function toggleAll(source) {
            checkboxes = document.getElementsByName('filenames');
            for(var i=0, n=checkboxes.length;i<n;i++) {
                checkboxes[i].checked = source.checked;
            }
            toggleBulkBtn();
        }
        
        // Add listener to all checkboxes to toggle button visibility
        document.addEventListener('change', function(e) {
            if(e.target.name === 'filenames') {
                toggleBulkBtn();
            }
        });

        function toggleBulkBtn() {
            const checkboxes = document.querySelectorAll('input[name="filenames"]:checked');
            const btn = document.getElementById('bulk-del-btn');
            if(checkboxes.length > 0) {
                btn.classList.remove('hidden');
            } else {
                btn.classList.add('hidden');
            }
        }

        function submitBulkDelete() {
            if(confirm("Are you sure you want to delete selected items?")) {
                document.getElementById('bulk-delete-form').submit();
            }
        }

        function deleteSingle(name) {
            if(confirm('Delete ' + name + '?')) {
                // We create a temporary form to submit to existing single delete route
                // Or we could just use the bulk route with one item?
                // Let's stick to using the existing single delete route via a dynamic form or fetch
                // Easier: Just create a form on the fly
                var f = document.createElement('form');
                f.style.display = 'none';
                f.method = 'POST';
                f.action = "{{ url_for('delete_file') }}";
                
                var i1 = document.createElement('input');
                i1.name = 'path';
                i1.value = "{{ current_path }}";
                f.appendChild(i1);
                
                var i2 = document.createElement('input');
                i2.name = 'filename';
                i2.value = name;
                f.appendChild(i2);
                
                document.body.appendChild(f);
                f.submit();
            }
        }

        setInterval(() => {
            fetch('/api/stats').then(r => r.json()).then(d => {
                document.getElementById('cpu').innerText = d.cpu;
                document.getElementById('mem').innerText = d.mem;
                document.getElementById('temp').innerText = d.gpu_temp;
                document.getElementById('disk-used').innerText = d.disk.percent;
            });
        }, 5000); 
    </script>
</body>
</html>
    '''
    return render_template_string(html, files=files, styles=GLOBAL_STYLES, current_path=current_path, parent_path=parent_path)

@app.route('/terminal', methods=['GET', 'POST'])
def terminal():
    if request.method == 'POST':
        new_url = request.form.get('shell_url')
        if new_url:
            if save_shell_url(new_url):
                flash('Terminal URL updated!', 'success')
            else:
                flash('Error saving settings.', 'error')
        return redirect(url_for('terminal'))

    current_url = get_saved_shell_url()

    html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Remote Shell</title>
        <script src="https://cdn.tailwindcss.com"></script>
        <style>{{ styles | safe }}</style>
    </head>
    <body class="p-4 flex justify-center items-start min-h-screen">
        <div class="container-sm p-8 rounded-xl shadow-2xl w-full bg-[#1e1e1e]">
            <h1 class="text-3xl font-bold mb-6 border-b border-gray-700 pb-2 header-text">RPi Remote Shell 💻</h1>
            
            {% with messages = get_flashed_messages(with_categories=true) %}
              {% if messages %}
                {% for category, message in messages %}
                  <div class="p-3 mb-4 rounded text-sm {% if category == 'success' %}flash-success{% else %}flash-error{% endif %}">{{ message }}</div>
                {% endfor %}
              {% endif %}
            {% endwith %}

            <p class="mb-2 secondary-text">Current Link:</p>
            <a href="{{ shell_url }}" target="_blank" class="block w-full py-4 px-4 bg-red-700 hover:bg-red-800 text-white font-bold text-lg rounded-lg shadow-xl mb-8 text-center">
                🚀 Open Terminal
            </a>

            <div class="bg-[#2a2a2a] p-4 rounded-lg mb-6">
                <h3 class="text-gray-300 font-bold mb-2">⚙️ Settings: Change Link</h3>
                <form method="POST" class="flex flex-col space-y-3">
                    <label class="text-xs secondary-text">Paste your new Raspberry Pi Connect URL here:</label>
                    <input type="text" name="shell_url" value="{{ shell_url }}" class="p-2 rounded input-field border border-gray-600 w-full">
                    <button type="submit" class="py-2 px-4 bg-blue-600 hover:bg-blue-700 text-white font-bold rounded self-end">Save New Link</button>
                </form>
            </div>

            <a href="{{ url_for('upload_file') }}" class="block text-center text-gray-400 hover:text-white mt-4">← Back to File Manager</a>
        </div>
    </body>
    </html>
    '''
    return render_template_string(html, shell_url=current_url, styles=GLOBAL_STYLES)

@app.route('/create_file', methods=['POST'])
def create_file():
    path = get_safe_path(request.form.get('path'))
    name = request.form.get('new_filename', '').strip()
    if not name: return redirect(url_for('upload_file', path=path))
    
    # Simple security for filename
    safe_name = secure_filename(name)
    # If secure_filename strips everything, fallback or error. 
    # But let's assume valid. If empty after secure, maybe user input illegal chars?
    if not safe_name: safe_name = "unnamed.txt"

    # Default extension if none
    if '.' not in safe_name: safe_name += '.py'
    
    full_path = os.path.join(path, safe_name)
    
    if not os.path.exists(full_path):
        try:
            with open(full_path, 'w') as f: f.write("# New file\n")
            flash(f'Created {safe_name}', 'success')
            return redirect(url_for('edit_file', path=path, filename=safe_name))
        except Exception as e:
            flash(f'Error creating file: {e}', 'error')
    else:
        flash('File exists', 'error')
        
    return redirect(url_for('upload_file', path=path))

@app.route('/create_folder', methods=['POST'])
def create_folder():
    path = get_safe_path(request.form.get('path'))
    folder_name = request.form.get('folder_name', '').strip()
    
    if folder_name:
        safe_name = secure_filename(folder_name)
        if not safe_name: safe_name = "NewFolder"
        full_path = os.path.join(path, safe_name)
        try:
            os.makedirs(full_path, exist_ok=True)
            flash(f'Created folder {safe_name}', 'success')
        except Exception as e:
            flash(f'Error creating folder: {e}', 'error')
            
    return redirect(url_for('upload_file', path=path))

@app.route('/delete_multiple', methods=['POST'])
def delete_multiple_files():
    path = get_safe_path(request.form.get('path'))
    filenames = request.form.getlist('filenames')
    
    if not filenames:
        flash('No files selected', 'error')
        return redirect(url_for('upload_file', path=path))
        
    success_count = 0
    error_count = 0
    
    for name in filenames:
        full_path = os.path.join(path, name)
        try:
            if os.path.isfile(full_path):
                os.remove(full_path)
                success_count += 1
            elif os.path.isdir(full_path):
                shutil.rmtree(full_path)
                success_count += 1
            else:
                 error_count += 1 # Not found
        except Exception as e:
            print(f"Error deleting {name}: {e}")
            error_count += 1
            
    if success_count > 0:
        flash(f'Deleted {success_count} items.', 'success')
    if error_count > 0:
        flash(f'Failed to delete {error_count} items.', 'error')
        
    return redirect(url_for('upload_file', path=path))

@app.route('/edit', methods=['GET', 'POST'])
def edit_file():
    # Pass path in args or specific form param
    path = request.args.get('path') or request.form.get('path')
    name = request.args.get('filename') or request.form.get('filename')
    
    if not path or not name:
        return redirect(url_for('upload_file'))

    path = get_safe_path(path)
    # We use basename here to ensure we are looking in 'path'
    safe_name = os.path.basename(name) 
    full_path = os.path.join(path, safe_name)

    if not allowed_for_edit(safe_name) or not os.path.exists(full_path) or not os.path.isfile(full_path):
        flash('Cannot edit this file', 'error')
        return redirect(url_for('upload_file', path=path))

    if request.method == 'POST':
        content = request.form.get('content')
        try:
            with open(full_path, 'w', encoding='utf-8') as f: f.write(content)
            flash(f'Saved changes to {safe_name}', 'success')
        except Exception as e:
             flash(f'Error saving: {e}', 'error')
        return redirect(url_for('upload_file', path=path))
    
    try:
        with open(full_path, 'r', encoding='utf-8') as f: content = f.read()
    except Exception as e:
        flash(f'Error reading file: {e}', 'error')
        return redirect(url_for('upload_file', path=path))
    
    ext = safe_name.rsplit('.', 1)[1].lower() if '.' in safe_name else ''
    mode = "python"
    if ext in ['json']: mode = "javascript";
    elif ext in ['html']: mode = "htmlmixed";
    elif ext in ['css']: mode = "css";
    elif ext in ['sh', 'yaml', 'yml']: mode = "shell";

    html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="utf-8">
        <script src="https://cdn.tailwindcss.com"></script>
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/codemirror.min.css">
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/theme/dracula.min.css">
        <style>{{ styles | safe }}</style>
    </head>
    <body class="p-2 flex justify-center items-start min-h-screen bg-[#121212]">
        <div class="container-full p-4 rounded-xl shadow-2xl w-full bg-[#1e1e1e] flex flex-col h-screen">
            <div class="flex justify-between items-center mb-2">
                <h1 class="text-xl font-bold text-gray-200">Editing: <span class="text-red-500">{{ name }}</span></h1>
                <div>
                    <a href="{{ url_for('upload_file', path=path) }}" class="mr-4 text-gray-400 hover:text-white">Cancel</a>
                    <button onclick="document.getElementById('edit-form').submit()" class="btn-primary py-2 px-6 rounded font-bold">Save Changes</button>
                </div>
            </div>
            
            <form id="edit-form" method="POST" class="flex-grow flex flex-col">
                <input type="hidden" name="path" value="{{ path }}">
                <input type="hidden" name="filename" value="{{ name }}">
                <textarea id="code-editor" name="content">{{ content }}</textarea>
            </form>
        </div>

        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/codemirror.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/python/python.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/javascript/javascript.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/css/css.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/xml/xml.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/htmlmixed/htmlmixed.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.5/mode/shell/shell.min.js"></script>

        <script>
            var editor = CodeMirror.fromTextArea(document.getElementById("code-editor"), {
                lineNumbers: true,
                mode: "{{ mode }}",
                theme: "dracula",
                indentUnit: 4,
                matchBrackets: true,
                lineWrapping: false
            });
            setTimeout(function() { editor.refresh(); }, 100);
        </script>
    </body>
    </html>
    '''
    return render_template_string(html, name=safe_name, path=path, content=content, styles=GLOBAL_STYLES, mode=mode)

@app.route('/download')
def download_file():
    path = request.args.get('path')
    name = request.args.get('filename')
    
    if not path or not name:
        return redirect(url_for('upload_file'))
        
    path = get_safe_path(path)
    # Using send_from_directory with safe path and name
    return send_from_directory(path, name, as_attachment=True)

@app.route('/delete', methods=['POST'])
def delete_file():
    path = get_safe_path(request.form.get('path'))
    name = request.form.get('filename')
    
    if not name: return redirect(url_for('upload_file', path=path))
    
    full_path = os.path.join(path, name) # name might handle dirs too
    
    try:
        if os.path.isfile(full_path):
            os.remove(full_path)
            flash(f'Deleted {name}', 'success')
        elif os.path.isdir(full_path):
            shutil.rmtree(full_path)
            flash(f'Deleted folder {name}', 'success')
        else:
             flash('File not found', 'error')
    except Exception as e: 
        flash(f'Error deleting: {e}', 'error')
        
    return redirect(url_for('upload_file', path=path))

@app.route('/rename', methods=['POST'])
def rename_file():
    path = get_safe_path(request.form.get('path'))
    old_name = request.form.get('old_filename')
    new_name = request.form.get('new_filename')
    
    if not old_name or not new_name:
        return redirect(url_for('upload_file', path=path))
    
    # We allow renaming folders too, so basic sanitization but keep structure?
    # Simple secure_filename might be too aggressive for keeping extensions or spaces if we want them?
    # But for safety, let's stick to simple or slightly flexible. 
    # Let's assume user wants to rename safely.
    
    old_full = os.path.join(path, old_name)
    new_full = os.path.join(path, new_name) # BEWARE: Directory traversal if new_name has slashes.
    
    # Validation: New name should not contain slashes to stay in same dir
    if os.path.dirname(new_name) != '':
         flash('Invalid new name', 'error')
         return redirect(url_for('upload_file', path=path))

    if os.path.exists(old_full) and not os.path.exists(new_full):
        try:
            os.rename(old_full, new_full)
            flash('Renamed', 'success')
        except Exception as e:
            flash(f'Error renaming: {e}', 'error')
    else:
        flash('Error renaming (check if exists)', 'error')
    return redirect(url_for('upload_file', path=path))

@app.route('/reboot', methods=['POST'])
def reboot_system():
    # Use Popen to background the reboot command, allowing Flask to return the response first.
    # sleeping 1s ensures the HTML response "Rebooting..." reaches the client.
    subprocess.Popen(["sh", "-c", "sleep 1 && sudo reboot"])
    return "Rebooting system... Connection will be lost.", 200

if __name__ == '__main__':
    # OPTIMIZED: Debug mode disabled for better performance and security.
    app.run(debug=False, host='0.0.0.0', port=5000)
