import os
import re
import json
import shutil
import queue
import hashlib
import threading
import webbrowser
from datetime import datetime
from urllib.parse import parse_qs
from http.server import HTTPServer, BaseHTTPRequestHandler
import socketserver
from PIL import Image
from PIL.ExifTags import TAGS

# Global Application State
state = {
    'source_dir': '',
    'target_dir': '',
    'scanning': False,
    'organizing': False,
    'processed_count': 0,
    'total_count': 0,
    'current_file': '',
    'errors': [],
    'scan_results': [],
    'duplicates': [],
    'dup_scanning': False,
    'dup_deleting': False,
    'dup_mode': 'content'
}

state_lock = threading.Lock()
gui_queue = queue.Queue()

MONTHS_TR = {
    1: "Ocak", 2: "Şubat", 3: "Mart", 4: "Nisan", 5: "Mayıs", 6: "Haziran",
    7: "Temmuz", 8: "Ağustos", 9: "Eylül", 10: "Ekim", 11: "Kasım", 12: "Aralık"
}

def get_best_date(file_path):
    filename = os.path.basename(file_path)
    ext = os.path.splitext(filename)[1].lower()
    
    print(f"[DEBUG] get_best_date basladi: {filename}")
    # 1. Try EXIF for images
    if ext in ('.jpg', '.jpeg', '.png', '.webp', '.tiff'):
        try:
            print(f"[DEBUG] EXIF okunuyor: {filename}")
            with Image.open(file_path) as img:
                exif_data = img._getexif()
                if exif_data:
                    for tag_id, value in exif_data.items():
                        tag_name = TAGS.get(tag_id, tag_id)
                        if tag_name in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
                            if isinstance(value, str):
                                match = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})", value.strip())
                                if match:
                                    year, month, day = match.groups()
                                    print(f"[DEBUG] EXIF basarili: {year}-{month}-{day}")
                                    return int(year), int(month), int(day), "EXIF"
            print(f"[DEBUG] EXIF verisi bulunamadi: {filename}")
        except Exception as e:
            print(f"[DEBUG] EXIF okunurken hata: {e}")
            
    # 2. Try Filename Regex
    print(f"[DEBUG] Dosya adi regex kontrol ediliyor: {filename}")
    # Match YYYYMMDD (like 20180825)
    match1 = re.search(r"(?<!\d)(19\d{2}|20\d{2})([0-1]\d)([0-3]\d)(?!\d)", filename)
    if match1:
        year, month, day = match1.groups()
        try:
            y, m, d = int(year), int(month), int(day)
            datetime(y, m, d) # Validate date
            print(f"[DEBUG] Regex YYYYMMDD basarili: {y}-{m}-{d}")
            return y, m, d, "Dosya Adı"
        except ValueError:
            pass
            
    # Match YYYY-MM-DD or YYYY_MM_DD
    match2 = re.search(r"(?<!\d)(19\d{2}|20\d{2})[-_\.]([0-1]\d)[-_\.]([0-3]\d)(?!\d)", filename)
    if match2:
        year, month, day = match2.groups()
        try:
            y, m, d = int(year), int(month), int(day)
            datetime(y, m, d) # Validate date
            print(f"[DEBUG] Regex YYYY-MM-DD basarili: {y}-{m}-{d}")
            return y, m, d, "Dosya Adı"
        except ValueError:
            pass
            
    # 3. Fallback to file system time (oldest of mtime and ctime)
    print(f"[DEBUG] Sistem zamani kontrol ediliyor: {filename}")
    try:
        mtime = os.path.getmtime(file_path)
        ctime = os.path.getctime(file_path)
        oldest = min(mtime, ctime)
        dt = datetime.fromtimestamp(oldest)
        print(f"[DEBUG] Sistem zamani basarili: {dt.year}-{dt.month}-{dt.day}")
        return dt.year, dt.month, dt.day, "Dosya Zamanı (Sistem)"
    except Exception as e:
        print(f"[DEBUG] Sistem zamani okunurken hata: {e}")
        
    print(f"[DEBUG] Tarih bulunamadi: {filename}")
    return None, None, None, "Bilinmeyen"

def scan_thread_target():
    global state
    print("[DEBUG] scan_thread_target basladi")
    with state_lock:
        state['scanning'] = True
        state['scan_results'] = []
        state['errors'] = []
        state['processed_count'] = 0
        state['total_count'] = 0
        source_dir = state['source_dir']
        target_dir = state['target_dir']
        
    if not source_dir or not os.path.exists(source_dir):
        print("[DEBUG] Gecersiz kaynak dizin")
        with state_lock:
            state['errors'].append("Geçersiz kaynak dizin.")
            state['scanning'] = False
        return
        
    photo_exts = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp', '.heic')
    video_exts = ('.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.3gp', '.mpeg', '.mpg')
    
    print(f"[DEBUG] Kaynak dizin taranıyor: {source_dir}")
    all_files = []
    for root, _, filenames in os.walk(source_dir):
        # Skip scanning target directory if it is inside source directory to prevent infinite loops
        if target_dir and os.path.abspath(root).startswith(os.path.abspath(target_dir)):
            continue
        for f in filenames:
            ext = os.path.splitext(f)[1].lower()
            if ext in photo_exts or ext in video_exts:
                all_files.append(os.path.join(root, f))
                
    print(f"[DEBUG] Toplam taranacak dosya: {len(all_files)}")
    with state_lock:
        state['total_count'] = len(all_files)
        
    results = []
    for i, file_path in enumerate(all_files):
        print(f"[DEBUG] Dongu - dosya {i+1}/{len(all_files)}: {file_path}")
        try:
            filename = os.path.basename(file_path)
            ext = os.path.splitext(filename)[1].lower()
            file_size = os.path.getsize(file_path)
            
            y, m, d, source = get_best_date(file_path)
            media_type = "Fotoğraf" if ext in photo_exts else "Video"
            
            # Prepend immediate parent directory name if file is in a subfolder
            rel_dir = os.path.dirname(os.path.relpath(file_path, source_dir))
            if rel_dir:
                parent_dir_name = os.path.basename(os.path.dirname(file_path))
                if not filename.startswith(f"{parent_dir_name}_"):
                    new_filename = f"{parent_dir_name}_{filename}"
                else:
                    new_filename = filename
            else:
                new_filename = filename

            if y and m:
                month_name = MONTHS_TR.get(m, f"{m:02d}")
                dest_dir_name = f"{month_name}-{y}"
                dest_rel_path = os.path.join(str(y), dest_dir_name, new_filename)
            else:
                dest_rel_path = os.path.join("Bilinmeyen_Tarih", new_filename)
                
            results.append({
                "source_path": file_path,
                "rel_source_path": os.path.relpath(file_path, source_dir),
                "dest_rel_path": dest_rel_path,
                "filename": new_filename,
                "file_size": file_size,
                "year": str(y) if y else "Bilinmeyen",
                "month": MONTHS_TR.get(m, "Bilinmeyen") if m else "Bilinmeyen",
                "date_source": source,
                "media_type": media_type
            })
            print(f"[DEBUG] Dosya eklendi: {filename}")
        except Exception as e:
            print(f"[DEBUG] Dongu hatasi: {e}")
            with state_lock:
                state['errors'].append(f"Tarama hatası ({file_path}): {str(e)}")
                
        with state_lock:
            state['processed_count'] = i + 1
            print(f"[DEBUG] processed_count guncellendi: {state['processed_count']}")
            
    with state_lock:
        state['scan_results'] = results
        state['scanning'] = False
    print("[DEBUG] scan_thread_target tamamlandi")

def organize_thread_target():
    global state
    with state_lock:
        state['organizing'] = True
        state['processed_count'] = 0
        state['errors'] = []
        target_dir = state['target_dir']
        files_to_copy = list(state['scan_results'])
        
    if not target_dir:
        with state_lock:
            state['errors'].append("Geçersiz hedef dizin.")
            state['organizing'] = False
        return
        
    os.makedirs(target_dir, exist_ok=True)
    
    for i, item in enumerate(files_to_copy):
        try:
            src = item['source_path']
            dest_rel = item['dest_rel_path']
            
            dest_full = os.path.join(target_dir, dest_rel)
            dest_dir = os.path.dirname(dest_full)
            os.makedirs(dest_dir, exist_ok=True)
            
            # Resolve naming conflicts
            if os.path.exists(dest_full):
                base, ext = os.path.splitext(dest_full)
                counter = 1
                while os.path.exists(f"{base}_{counter}{ext}"):
                    counter += 1
                dest_full = f"{base}_{counter}{ext}"
                item['dest_rel_path'] = os.path.relpath(dest_full, target_dir)
                
            with state_lock:
                state['current_file'] = item['rel_source_path']
                
            # Copy file preserving metadata
            shutil.copy2(src, dest_full)
            
        except Exception as e:
            with state_lock:
                state['errors'].append(f"Kopyalama hatası ({item['rel_source_path']}): {str(e)}")
                
        with state_lock:
            state['processed_count'] = i + 1
            
    with state_lock:
        state['organizing'] = False

def calculate_md5(file_path):
    hash_md5 = hashlib.md5()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()
    except Exception:
        return None

def get_exif_metadata(file_path):
    metadata = {
        "exif_date": None,
        "dimensions": None,
        "camera": None
    }
    ext = os.path.splitext(file_path)[1].lower()
    if ext in ('.jpg', '.jpeg', '.png', '.webp', '.tiff'):
        try:
            with Image.open(file_path) as img:
                metadata["dimensions"] = f"{img.width}x{img.height}"
                exif_data = img._getexif()
                if exif_data:
                    for tag_id, value in exif_data.items():
                        tag_name = TAGS.get(tag_id, tag_id)
                        if tag_name == "DateTimeOriginal" and isinstance(value, str):
                            metadata["exif_date"] = value.strip()
                        elif tag_name == "Model" and isinstance(value, str):
                            metadata["camera"] = value.strip()
        except Exception:
            pass
    return metadata

def scan_duplicates_thread_target():
    global state
    with state_lock:
        state['dup_scanning'] = True
        state['processed_count'] = 0
        state['total_count'] = 0
        state['duplicates'] = []
        target_dir = state['target_dir']
        mode = state.get('dup_mode', 'content')
        
    if not target_dir or not os.path.exists(target_dir):
        with state_lock:
            state['dup_scanning'] = False
        return
        
    all_files = []
    for root, _, filenames in os.walk(target_dir):
        for f in filenames:
            all_files.append(os.path.join(root, f))
            
    duplicates = []
    
    if mode == 'content':
        # 1. Group by size first for efficiency
        with state_lock:
            state['total_count'] = len(all_files)
            state['processed_count'] = 0
            
        files_by_size = {}
        for i, file_path in enumerate(all_files):
            try:
                size = os.path.getsize(file_path)
                if size not in files_by_size:
                    files_by_size[size] = []
                files_by_size[size].append(file_path)
            except Exception:
                pass
            with state_lock:
                state['processed_count'] = i + 1
                
        potential_dups = {size: paths for size, paths in files_by_size.items() if len(paths) > 1}
        total_hash_runs = sum(len(paths) for paths in potential_dups.values())
        
        with state_lock:
            state['total_count'] = total_hash_runs
            state['processed_count'] = 0
            
        hash_processed = 0
        groups = {}
        for size, paths in potential_dups.items():
            for path in paths:
                md5 = calculate_md5(path)
                hash_processed += 1
                with state_lock:
                    state['processed_count'] = hash_processed
                    state['current_file'] = os.path.relpath(path, target_dir)
                    
                if md5:
                    try:
                        mtime = os.path.getmtime(path)
                        mtime_str = datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')
                    except Exception:
                        mtime_str = ""
                        
                    meta = get_exif_metadata(path)
                    
                    key = (size, md5)
                    if key not in groups:
                        groups[key] = []
                    groups[key].append({
                        "path": path,
                        "rel_path": os.path.relpath(path, target_dir),
                        "name": os.path.basename(path),
                        "mtime": mtime_str,
                        "size": size,
                        "exif_date": meta["exif_date"],
                        "dimensions": meta["dimensions"],
                        "camera": meta["camera"]
                    })
                    
        for key, group_files in groups.items():
            if len(group_files) > 1:
                def sort_key(item):
                    name = item['name']
                    base = os.path.splitext(name)[0]
                    has_suffix = bool(re.search(r'_\d+$', base))
                    return (has_suffix, len(name), item['path'])
                    
                sorted_group = sorted(group_files, key=sort_key)
                master = sorted_group[0]
                copies = sorted_group[1:]
                
                duplicates.append({
                    "root_name": os.path.splitext(master['name'])[0],
                    "size": key[0],
                    "md5": key[1],
                    "master": master,
                    "copies": copies
                })
                
    elif mode == 'exif':
        # Group by EXIF Date taken
        photo_exts = ('.jpg', '.jpeg', '.png', '.webp', '.tiff')
        image_files = [p for p in all_files if os.path.splitext(p)[1].lower() in photo_exts]
        
        with state_lock:
            state['total_count'] = len(image_files)
            state['processed_count'] = 0
            
        groups = {}
        for i, path in enumerate(image_files):
            with state_lock:
                state['processed_count'] = i + 1
                state['current_file'] = os.path.relpath(path, target_dir)
                
            meta = get_exif_metadata(path)
            exif_date = meta["exif_date"]
            
            if exif_date:
                try:
                    mtime = os.path.getmtime(path)
                    mtime_str = datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')
                    size = os.path.getsize(path)
                except Exception:
                    mtime_str = ""
                    size = 0
                    
                key = exif_date
                if key not in groups:
                    groups[key] = []
                groups[key].append({
                    "path": path,
                    "rel_path": os.path.relpath(path, target_dir),
                    "name": os.path.basename(path),
                    "mtime": mtime_str,
                    "size": size,
                    "exif_date": exif_date,
                    "dimensions": meta["dimensions"],
                    "camera": meta["camera"]
                })
                
        for key, group_files in groups.items():
            if len(group_files) > 1:
                def sort_key(item):
                    name = item['name']
                    base = os.path.splitext(name)[0]
                    has_suffix = bool(re.search(r'_\d+$', base))
                    return (-item['size'], has_suffix, len(name), item['path'])
                    
                sorted_group = sorted(group_files, key=sort_key)
                master = sorted_group[0]
                copies = sorted_group[1:]
                
                duplicates.append({
                    "root_name": f"Çekim Tarihi: {key}",
                    "size": master['size'],
                    "md5": "EXIF_MODE",
                    "master": master,
                    "copies": copies
                })
                
    with state_lock:
        state['duplicates'] = duplicates
        state['dup_scanning'] = False
        
def delete_duplicates_thread_target(paths_to_delete):
    global state
    with state_lock:
        state['dup_deleting'] = True
        state['processed_count'] = 0
        state['total_count'] = len(paths_to_delete)
        
    for i, path in enumerate(paths_to_delete):
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception as e:
            with state_lock:
                state['errors'].append(f"Silme hatası ({path}): {str(e)}")
        with state_lock:
            state['processed_count'] = i + 1
            
    with state_lock:
        state['dup_deleting'] = False
        
    scan_duplicates_thread_target()

class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True

class APIHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress server logs to keep terminal clean
        pass
        
    def do_GET(self):
        global state
        if self.path == '/':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(HTML_TEMPLATE.encode('utf-8'))
        elif self.path == '/api/status':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            with state_lock:
                status_data = {
                    'source_dir': state['source_dir'],
                    'target_dir': state['target_dir'],
                    'scanning': state['scanning'],
                    'organizing': state['organizing'],
                    'processed_count': state['processed_count'],
                    'total_count': state['total_count'],
                    'current_file': state['current_file'],
                    'errors_count': len(state['errors']),
                    'errors': state['errors'][-10:],
                    'dup_scanning': state['dup_scanning'],
                    'dup_deleting': state['dup_deleting']
                }
            self.wfile.write(json.dumps(status_data).encode('utf-8'))
        elif self.path == '/api/results':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            with state_lock:
                self.wfile.write(json.dumps(state['scan_results']).encode('utf-8'))
        elif self.path == '/api/duplicates':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            with state_lock:
                self.wfile.write(json.dumps(state['duplicates']).encode('utf-8'))
        else:
            self.send_response(404)
            self.end_headers()
            
    def do_POST(self):
        global state
        if self.path == '/api/select-source':
            event = threading.Event()
            holder = {'path': ''}
            gui_queue.put(('select_source', event, holder))
            event.wait()
            
            path = holder['path']
            if path:
                with state_lock:
                    state['source_dir'] = path
                    
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'path': path}).encode('utf-8'))
            
        elif self.path == '/api/select-target':
            event = threading.Event()
            holder = {'path': ''}
            gui_queue.put(('select_target', event, holder))
            event.wait()
            
            path = holder['path']
            if path:
                with state_lock:
                    state['target_dir'] = path
                    
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'path': path}).encode('utf-8'))
            
        elif self.path == '/api/scan':
            with state_lock:
                if state['scanning'] or state['organizing']:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Server is busy.")
                    return
            
            threading.Thread(target=scan_thread_target, daemon=True).start()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Scan started.")
            
        elif self.path == '/api/organize':
            with state_lock:
                if state['scanning'] or state['organizing']:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Server is busy.")
                    return
            
            threading.Thread(target=organize_thread_target, daemon=True).start()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Organization started.")
            
        elif self.path == '/api/reset':
            with state_lock:
                if not state['scanning'] and not state['organizing']:
                    state['scan_results'] = []
                    state['processed_count'] = 0
                    state['total_count'] = 0
                    state['current_file'] = ''
                    state['errors'] = []
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Reset complete.")
            
        elif self.path == '/api/scan-duplicates':
            with state_lock:
                if state['dup_scanning'] or state['dup_deleting']:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Server is busy.")
                    return
            
            content_length = int(self.headers.get('Content-Length', 0))
            mode = 'content'
            if content_length > 0:
                try:
                    post_data = self.rfile.read(content_length)
                    data = json.loads(post_data.decode('utf-8'))
                    mode = data.get('mode', 'content')
                except Exception:
                    pass
            
            with state_lock:
                state['dup_mode'] = mode
            
            threading.Thread(target=scan_duplicates_thread_target, daemon=True).start()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Duplicate scan started.")
            
        elif self.path == '/api/delete-duplicates':
            with state_lock:
                if state['dup_scanning'] or state['dup_deleting']:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"Server is busy.")
                    return
            
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            try:
                data = json.loads(post_data.decode('utf-8'))
                paths_to_delete = data.get('paths', [])
                threading.Thread(target=delete_duplicates_thread_target, args=(paths_to_delete,), daemon=True).start()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Deletion started.")
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(f"Error: {e}".encode('utf-8'))
            
        else:
            self.send_response(404)
            self.end_headers()

def gui_thread_loop():
    while True:
        try:
            task = gui_queue.get(timeout=0.5)
            if task is None:
                break
            action, event, holder = task
            
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            
            if action == 'select_source':
                path = filedialog.askdirectory(parent=root, title="Kaynak Klasör Seçin")
            elif action == 'select_target':
                path = filedialog.askdirectory(parent=root, title="Hedef Klasör Seçin (Yeni/Boş Klasör Önerilir)")
            else:
                path = ''
                
            root.destroy()
            holder['path'] = path
            event.set()
        except queue.Empty:
            continue
        except Exception as e:
            print(f"GUI Thread hatası: {e}")

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Fotoğraf & Video Arşiv Düzenleyici</title>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg-color: #0b0c10;
            --panel-bg: rgba(20, 22, 37, 0.7);
            --card-border: rgba(255, 255, 255, 0.08);
            --text-primary: #f3f4f6;
            --text-secondary: #9ca3af;
            --accent-primary: #6366f1;
            --accent-secondary: #06b6d4;
            --glow-color: rgba(99, 102, 241, 0.15);
            --danger-color: #ef4444;
            --success-color: #10b981;
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'Outfit', sans-serif;
        }

        body {
            background-color: var(--bg-color);
            background-image: 
                radial-gradient(at 10% 20%, rgba(99, 102, 241, 0.05) 0px, transparent 50%),
                radial-gradient(at 90% 80%, rgba(6, 182, 212, 0.05) 0px, transparent 50%);
            background-attachment: fixed;
            color: var(--text-primary);
            min-height: 100vh;
            overflow-x: hidden;
        }

        /* Scrollbar styling */
        ::-webkit-scrollbar {
            width: 8px;
            height: 8px;
        }
        ::-webkit-scrollbar-track {
            background: rgba(255, 255, 255, 0.02);
        }
        ::-webkit-scrollbar-thumb {
            background: rgba(255, 255, 255, 0.1);
            border-radius: 4px;
        }
        ::-webkit-scrollbar-thumb:hover {
            background: var(--accent-primary);
        }

        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 24px 40px;
            background: rgba(11, 12, 16, 0.8);
            backdrop-filter: blur(10px);
            border-bottom: 1px solid var(--card-border);
            position: sticky;
            top: 0;
            z-index: 100;
        }

        .logo {
            font-size: 24px;
            font-weight: 700;
            background: linear-gradient(135deg, var(--accent-primary) 0%, var(--accent-secondary) 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            display: flex;
            align-items: center;
            gap: 8px;
        }

        .logo-icon {
            font-size: 28px;
        }

        .container {
            max-width: 1400px;
            margin: 32px auto;
            padding: 0 24px;
            display: grid;
            grid-template-columns: 450px 1fr;
            gap: 32px;
        }

        @media (max-width: 1100px) {
            .container {
                grid-template-columns: 1fr;
            }
        }

        .card {
            background: var(--panel-bg);
            backdrop-filter: blur(12px);
            border: 1px solid var(--card-border);
            border-radius: 20px;
            padding: 28px;
            box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.3);
            margin-bottom: 32px;
        }

        .card-title {
            font-size: 18px;
            font-weight: 600;
            margin-bottom: 20px;
            display: flex;
            align-items: center;
            gap: 10px;
            color: var(--text-primary);
        }

        .btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            width: 100%;
            padding: 14px 20px;
            border-radius: 12px;
            border: none;
            font-weight: 600;
            font-size: 15px;
            cursor: pointer;
            transition: all 0.3s ease;
            color: #fff;
            background: linear-gradient(135deg, var(--accent-primary) 0%, #4f46e5 100%);
            box-shadow: 0 4px 15px var(--glow-color);
        }

        .btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 6px 20px rgba(99, 102, 241, 0.35);
        }

        .btn:active {
            transform: translateY(1px);
        }

        .btn-outline {
            background: transparent;
            border: 1px solid var(--accent-primary);
            color: var(--accent-primary);
            box-shadow: none;
        }

        .btn-outline:hover {
            background: rgba(99, 102, 241, 0.05);
            color: #fff;
            border-color: #fff;
            box-shadow: none;
        }

        .btn:disabled {
            background: #27272a;
            color: #71717a;
            cursor: not-allowed;
            transform: none !important;
            box-shadow: none !important;
            border-color: transparent;
        }

        .path-box {
            background: rgba(0, 0, 0, 0.2);
            border: 1px dashed var(--card-border);
            border-radius: 10px;
            padding: 12px;
            font-family: monospace;
            font-size: 13px;
            word-break: break-all;
            min-height: 44px;
            margin-top: 8px;
            margin-bottom: 16px;
            color: var(--text-secondary);
            display: flex;
            align-items: center;
        }

        .path-box.active {
            border-color: var(--accent-secondary);
            color: var(--text-primary);
        }

        .stat-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 16px;
            margin-bottom: 24px;
        }

        .stat-card {
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid var(--card-border);
            border-radius: 12px;
            padding: 16px;
            text-align: center;
        }

        .stat-val {
            font-size: 24px;
            font-weight: 700;
            color: var(--accent-secondary);
            margin-bottom: 4px;
        }

        .stat-lbl {
            font-size: 13px;
            color: var(--text-secondary);
        }

        .chart-container {
            position: relative;
            margin: auto;
            height: 200px;
            width: 100%;
            margin-top: 16px;
        }

        /* Right panel preview area */
        .preview-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            flex-wrap: wrap;
            gap: 16px;
        }

        .search-input {
            background: rgba(0, 0, 0, 0.25);
            border: 1px solid var(--card-border);
            padding: 10px 16px;
            border-radius: 10px;
            color: var(--text-primary);
            font-size: 14px;
            width: 250px;
            transition: all 0.3s;
        }

        .search-input:focus {
            outline: none;
            border-color: var(--accent-primary);
            box-shadow: 0 0 10px rgba(99, 102, 241, 0.2);
        }

        .filter-tabs {
            display: flex;
            gap: 8px;
        }

        .filter-tab {
            padding: 8px 16px;
            border-radius: 8px;
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--card-border);
            color: var(--text-secondary);
            font-size: 13px;
            cursor: pointer;
            transition: all 0.2s;
        }

        .filter-tab:hover {
            background: rgba(255, 255, 255, 0.08);
            color: var(--text-primary);
        }

        .filter-tab.active {
            background: var(--accent-primary);
            color: #fff;
            border-color: var(--accent-primary);
        }

        .table-wrapper {
            max-height: 550px;
            overflow-y: auto;
            border: 1px solid var(--card-border);
            border-radius: 12px;
            background: rgba(0, 0, 0, 0.15);
        }

        table {
            width: 100%;
            border-collapse: collapse;
            font-size: 14px;
            text-align: left;
        }

        th {
            background: rgba(255, 255, 255, 0.02);
            padding: 14px 16px;
            color: var(--text-secondary);
            font-weight: 500;
            border-bottom: 1px solid var(--card-border);
            position: sticky;
            top: 0;
            z-index: 10;
            backdrop-filter: blur(5px);
        }

        td {
            padding: 12px 16px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.03);
            color: var(--text-primary);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 200px;
        }

        tr:hover td {
            background: rgba(255, 255, 255, 0.02);
        }

        .badge {
            display: inline-block;
            padding: 4px 8px;
            border-radius: 6px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
        }

        .badge-photo {
            background: rgba(99, 102, 241, 0.15);
            color: #818cf8;
            border: 1px solid rgba(99, 102, 241, 0.3);
        }

        .badge-video {
            background: rgba(6, 182, 212, 0.15);
            color: #22d3ee;
            border: 1px solid rgba(6, 182, 212, 0.3);
        }

        .badge-source {
            background: rgba(255, 255, 255, 0.05);
            color: var(--text-secondary);
            border: 1px solid var(--card-border);
        }

        /* Progress Modal Overlay */
        .progress-overlay {
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(11, 12, 16, 0.85);
            backdrop-filter: blur(15px);
            z-index: 1000;
            display: flex;
            align-items: center;
            justify-content: center;
            opacity: 0;
            pointer-events: none;
            transition: opacity 0.3s ease;
        }

        .progress-overlay.active {
            opacity: 1;
            pointer-events: all;
        }

        .progress-modal {
            background: var(--panel-bg);
            border: 1px solid var(--card-border);
            border-radius: 24px;
            padding: 40px;
            width: 90%;
            max-width: 600px;
            box-shadow: 0 20px 50px rgba(0, 0, 0, 0.5);
            text-align: center;
        }

        .progress-title {
            font-size: 22px;
            font-weight: 700;
            margin-bottom: 8px;
        }

        .progress-subtitle {
            font-size: 14px;
            color: var(--text-secondary);
            margin-bottom: 24px;
            height: 20px;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }

        .progress-container {
            background: rgba(255, 255, 255, 0.05);
            height: 12px;
            border-radius: 6px;
            overflow: hidden;
            margin-bottom: 16px;
            position: relative;
        }

        .progress-bar {
            background: linear-gradient(90deg, var(--accent-primary) 0%, var(--accent-secondary) 100%);
            height: 100%;
            width: 0%;
            border-radius: 6px;
            transition: width 0.1s linear;
        }

        .progress-percent {
            font-size: 32px;
            font-weight: 800;
            color: var(--accent-secondary);
            margin-bottom: 16px;
        }

        .progress-details {
            font-size: 14px;
            color: var(--text-primary);
        }

        .empty-preview {
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 100px 40px;
            color: var(--text-secondary);
            text-align: center;
        }

        .empty-icon {
            font-size: 64px;
            margin-bottom: 16px;
            opacity: 0.3;
        }

        .alert {
            padding: 16px;
            border-radius: 12px;
            margin-bottom: 20px;
            font-size: 14px;
            display: flex;
            align-items: center;
            gap: 12px;
        }

        .alert-success {
            background: rgba(16, 185, 129, 0.1);
            color: var(--success-color);
            border: 1px solid rgba(16, 185, 129, 0.2);
        }

        .alert-error {
            background: rgba(239, 68, 68, 0.1);
            color: var(--danger-color);
            border: 1px solid rgba(239, 68, 68, 0.2);
        }

        /* Tab Bar Styles */
        .tab-bar {
            display: flex;
            gap: 16px;
            padding: 0 40px;
            background: rgba(11, 12, 16, 0.4);
            border-bottom: 1px solid var(--card-border);
        }

        .tab-btn {
            background: transparent;
            border: none;
            color: var(--text-secondary);
            padding: 16px 24px;
            font-size: 15px;
            font-weight: 600;
            cursor: pointer;
            position: relative;
            transition: color 0.3s;
        }

        .tab-btn:hover {
            color: var(--text-primary);
        }

        .tab-btn.active {
            color: var(--accent-primary);
        }

        .tab-btn.active::after {
            content: '';
            position: absolute;
            bottom: 0;
            left: 0;
            right: 0;
            height: 3px;
            background: var(--accent-primary);
            border-radius: 3px 3px 0 0;
            box-shadow: 0 -2px 10px rgba(99, 102, 241, 0.5);
        }

        .tab-view {
            display: none;
        }

        .tab-view.active {
            display: block;
        }

        /* Duplicate Cleaner Custom Styles */
        .dup-group-card {
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid var(--card-border);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 20px;
        }

        .dup-group-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
            padding-bottom: 12px;
            margin-bottom: 12px;
        }

        .dup-master-info {
            background: rgba(16, 185, 129, 0.08);
            border: 1px solid rgba(16, 185, 129, 0.2);
            color: var(--success-color);
            padding: 10px 14px;
            border-radius: 8px;
            font-size: 13px;
            margin-bottom: 12px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }

        .dup-copy-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 8px 12px;
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.15);
            margin-bottom: 8px;
            font-size: 13px;
        }

        .dup-copy-checkbox {
            margin-right: 12px;
            width: 16px;
            height: 16px;
            accent-color: var(--accent-primary);
            cursor: pointer;
        }
    </style>
</head>
<body>

    <div class="header">
        <div class="logo">
            <span class="logo-icon">📂</span>
            <span>Foto & Video Arşivleyici</span>
        </div>
        <div>
            <span style="font-size: 14px; color: var(--text-secondary);">Local Server v1.0</span>
        </div>
    </div>

    <div class="tab-bar">
        <button id="tab-organizer" class="tab-btn active" onclick="switchTab('organizer')">📁 Arşiv Düzenleyici</button>
        <button id="tab-cleaner" class="tab-btn" onclick="switchTab('cleaner')">🔍 Çift Dosya Temizleyici</button>
    </div>

    <!-- View 1: Organizer -->
    <div id="organizer-view" class="tab-view active">
        <div class="container">
        <!-- Left Side Controls -->
        <div>
            <!-- Paths Selection -->
            <div class="card">
                <div class="card-title">
                    <span>1. Yol Tanımlamaları</span>
                </div>
                
                <p class="stat-lbl">Kaynak Klasör (Fotoğraf/Videoların Okunacağı Yer)</p>
                <div class="path-box" id="source-path-box">Seçilmedi</div>
                <button class="btn btn-outline" id="btn-select-source" onclick="selectFolder('source')">📂 Kaynak Klasör Seç</button>
                
                <div style="height: 24px;"></div>
                
                <p class="stat-lbl">Hedef Klasör (Arşivin Kopyalanacağı Yer)</p>
                <div class="path-box" id="target-path-box">Seçilmedi</div>
                <button class="btn btn-outline" id="btn-select-target" onclick="selectFolder('target')">📁 Hedef Klasör Seç</button>
            </div>

            <!-- Operations & Summary -->
            <div class="card" id="scan-ops-card" style="display: none;">
                <div class="card-title">
                    <span>2. Tarama Özeti</span>
                </div>
                
                <div class="stat-grid">
                    <div class="stat-card">
                        <div class="stat-val" id="stat-total-files">0</div>
                        <div class="stat-lbl">Toplam Dosya</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-val" id="stat-total-size">0 MB</div>
                        <div class="stat-lbl">Toplam Boyut</div>
                    </div>
                </div>

                <div class="stat-grid">
                    <div class="stat-card">
                        <div class="stat-val" id="stat-photos">0</div>
                        <div class="stat-lbl">Fotoğraf</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-val" id="stat-videos">0</div>
                        <div class="stat-lbl">Video</div>
                    </div>
                </div>

                <div class="chart-container">
                    <canvas id="typeChart"></canvas>
                </div>
                
                <div style="height: 32px;"></div>
                
                <button class="btn" id="btn-start-organize" onclick="startOrganizing()">🚀 Arşivlemeyi Başlat</button>
                <div style="height: 12px;"></div>
                <button class="btn btn-outline" style="border-color: var(--danger-color); color: var(--danger-color);" onclick="resetState()">Temizle / Yeniden Başlat</button>
            </div>
        </div>

        <!-- Right Side Preview Table -->
        <div>
            <div class="card" style="min-height: 600px;">
                <div class="preview-header">
                    <div class="card-title" style="margin-bottom: 0;">
                        <span>Önizleme Listesi</span>
                        <span id="preview-count-badge" class="badge badge-source" style="display:none;">0 dosya</span>
                    </div>
                    
                    <div style="display: flex; gap: 12px; flex-wrap: wrap;">
                        <input type="text" id="search-box" class="search-input" placeholder="Dosya adı ara..." oninput="filterTable()" style="display:none;">
                        <div class="filter-tabs" id="filter-tabs" style="display: none;">
                            <div class="filter-tab active" onclick="setMediaTypeFilter('Tümü')">Tümü</div>
                            <div class="filter-tab" onclick="setMediaTypeFilter('Fotoğraf')">Fotoğraflar</div>
                            <div class="filter-tab" onclick="setMediaTypeFilter('Video')">Videolar</div>
                        </div>
                    </div>
                </div>

                <div class="empty-preview" id="empty-state">
                    <div class="empty-icon">📂</div>
                    <h3>Henüz Tarama Yapılmadı</h3>
                    <p style="margin-top: 8px; max-width: 350px;">Klasör yollarını seçtikten sonra kaynak dizindeki fotoğraf ve videolar otomatik olarak taranıp burada listelenecektir.</p>
                    <div style="height: 24px;"></div>
                    <button class="btn" id="btn-scan-now" onclick="startScan()" style="width: auto; padding: 12px 28px;" disabled>Taramayı Başlat</button>
                </div>

                <div class="table-wrapper" id="table-container" style="display: none;">
                    <table>
                        <thead>
                            <tr>
                                <th>Dosya Adı</th>
                                <th>Medya Tipi</th>
                                <th>Hedef Klasör Yolu</th>
                                <th>Tarih Kaynağı</th>
                                <th>Boyut</th>
                            </tr>
                        </thead>
                        <tbody id="preview-tbody">
                            <!-- Rows will be injected here -->
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    </div>
    </div> <!-- Close organizer-view -->

    <!-- View 2: Cleaner -->
    <div id="cleaner-view" class="tab-view">
        <div class="container">
            <!-- Left Side Controls -->
            <div>
                <div class="card">
                    <div class="card-title">
                        <span>1. Hedef Klasör Kontrolü</span>
                    </div>
                    
                    <p class="stat-lbl">Hedef Klasör Yolu (Arşiv Dizininde Çiftleri Temizler)</p>
                    <div class="path-box" id="cleaner-target-path-box">Seçilmedi</div>
                    <button class="btn btn-outline" id="btn-cleaner-select-target" onclick="selectFolder('target')" style="margin-bottom: 16px;">📁 Hedef Klasör Seç / Değiştir</button>
                    
                    <p class="stat-lbl" style="margin-top: 16px;">Tarama Kriteri (Yöntem)</p>
                    <select id="dup-mode-select" class="search-input" style="width: 100%; margin-top: 8px; margin-bottom: 16px; background-color: rgba(0, 0, 0, 0.4); border: 1px solid var(--card-border); color: var(--text-primary); height: 44px; border-radius: 10px;">
                        <option value="content" selected style="background-color: var(--bg-color);">Birebir Aynı Dosyalar (Boyut & MD5 İçeriği)</option>
                        <option value="exif" style="background-color: var(--bg-color);">Fotoğraf Çekim Tarihine Göre (EXIF Tarihi)</option>
                    </select>
                    
                    <button class="btn" id="btn-scan-duplicates" onclick="startDuplicateScan()">🔍 Çift Dosyaları Tara</button>
                </div>

                <div class="card" id="dup-stats-card" style="display: none;">
                    <div class="card-title">
                        <span>2. Temizlik Özeti</span>
                    </div>
                    
                    <div class="stat-grid">
                        <div class="stat-card">
                            <div class="stat-val" id="stat-dup-groups">0</div>
                            <div class="stat-lbl">Tekrarlanan Grup</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-val" id="stat-dup-files">0</div>
                            <div class="stat-lbl">Silinecek Kopya</div>
                        </div>
                    </div>
                    
                    <div class="stat-card" style="margin-bottom: 24px;">
                        <div class="stat-val" id="stat-dup-savings" style="color: var(--success-color);">0 MB</div>
                        <div class="stat-lbl">Kazanılacak Alan</div>
                    </div>
                    
                    <button class="btn" id="btn-delete-duplicates" onclick="deleteSelectedDuplicates()" style="background: linear-gradient(135deg, var(--danger-color) 0%, #dc2626 100%); box-shadow: 0 4px 15px rgba(239, 68, 68, 0.25);">🗑️ Seçilen Kopyaları Sil</button>
                </div>
            </div>

            <!-- Right Side Duplicate List -->
            <div>
                <div class="card" style="min-height: 600px;">
                    <div class="preview-header">
                        <div class="card-title" style="margin-bottom: 0;">
                            <span>Çift Dosya Listesi</span>
                        </div>
                        <div style="display: flex; gap: 12px;" id="cleaner-actions-panel" style="display: none;">
                            <button class="btn btn-outline" style="width: auto; padding: 8px 16px; font-size: 13px;" onclick="selectAllCopies(true)">Tümünü Seç</button>
                            <button class="btn btn-outline" style="width: auto; padding: 8px 16px; font-size: 13px;" onclick="selectAllCopies(false)">Tümünü Kaldır</button>
                        </div>
                    </div>

                    <div class="empty-preview" id="cleaner-empty-state">
                        <div class="empty-icon">🔍</div>
                        <h3>Çift Dosya Araması Yapılmadı</h3>
                        <p style="margin-top: 8px; max-width: 350px;">Arşivleme işlemi tamamlandıktan sonra hedef klasördeki birbirinin tıpatıp aynısı olan (MD5, boyut, isim) çift kopyaları tarayıp temizleyebilirsiniz.</p>
                    </div>

                    <div id="duplicates-list-container" style="display: none; max-height: 550px; overflow-y: auto;">
                        <!-- Groups will be injected here -->
                    </div>
                </div>
            </div>
        </div>
    </div>

    <!-- Progress Overlay -->
    <div class="progress-overlay" id="progress-overlay">
        <div class="progress-modal">
            <div class="progress-title" id="progress-title">Dosyalar Arşivleniyor...</div>
            <div class="progress-subtitle" id="progress-subtitle">Hazırlanıyor...</div>
            
            <div class="progress-percent" id="progress-percent">0%</div>
            
            <div class="progress-container">
                <div class="progress-bar" id="progress-bar"></div>
            </div>
            
            <div class="progress-details" id="progress-details">0 / 0 dosya kopyalandı</div>
            
            <div id="success-alert-box" style="display: none; margin-top: 24px;">
                <div class="alert alert-success">
                    <span>🎉 Kopyalama ve arşivleme işlemi başarıyla tamamlandı! Hedef klasörü kontrol edebilirsiniz.</span>
                </div>
                <button class="btn" onclick="hideProgressOverlay()">Kapat</button>
            </div>
        </div>
    </div>

    <script>
        let fullResults = [];
        let typeChartInstance = null;
        let mediaTypeFilter = 'Tümü';
        let statusPollInterval = null;

        // On Load
        window.addEventListener('DOMContentLoaded', () => {
            pollStatus();
            statusPollInterval = setInterval(pollStatus, 1000);
        });

        function formatBytes(bytes, decimals = 2) {
            if (bytes === 0) return '0 Bytes';
            const k = 1024;
            const dm = decimals < 0 ? 0 : decimals;
            const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
        }

        let lastDupScanning = false;
        let lastDupDeleting = false;

        async function pollStatus() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();

                // Update paths text
                const srcBox = document.getElementById('source-path-box');
                const trgBox = document.getElementById('target-path-box');
                const cleanerTrgBox = document.getElementById('cleaner-target-path-box');
                
                if (data.source_dir) {
                    srcBox.textContent = data.source_dir;
                    srcBox.classList.add('active');
                } else {
                    srcBox.textContent = 'Seçilmedi';
                    srcBox.classList.remove('active');
                }

                if (data.target_dir) {
                    trgBox.textContent = data.target_dir;
                    trgBox.classList.add('active');
                    cleanerTrgBox.textContent = data.target_dir;
                    cleanerTrgBox.classList.add('active');
                } else {
                    trgBox.textContent = 'Seçilmedi';
                    trgBox.classList.remove('active');
                    cleanerTrgBox.textContent = 'Seçilmedi';
                    cleanerTrgBox.classList.remove('active');
                }

                // Enable/disable buttons based on paths
                const btnScanNow = document.getElementById('btn-scan-now');
                if (btnScanNow) {
                    if (data.source_dir && data.target_dir && !data.scanning && !data.organizing) {
                        btnScanNow.removeAttribute('disabled');
                    } else {
                        btnScanNow.setAttribute('disabled', 'true');
                    }
                }

                const btnScanDups = document.getElementById('btn-scan-duplicates');
                if (btnScanDups) {
                    if (data.target_dir && !data.dup_scanning && !data.dup_deleting && !data.scanning && !data.organizing) {
                        btnScanDups.removeAttribute('disabled');
                    } else {
                        btnScanDups.setAttribute('disabled', 'true');
                    }
                }

                // Enable/disable path selection buttons based on server activity
                const btnSelectSource = document.getElementById('btn-select-source');
                const btnSelectTarget = document.getElementById('btn-select-target');
                const btnCleanerSelectTarget = document.getElementById('btn-cleaner-select-target');
                const isBusy = data.scanning || data.organizing || data.dup_scanning || data.dup_deleting;
                if (!isBusy) {
                    if (btnSelectSource) btnSelectSource.removeAttribute('disabled');
                    if (btnSelectTarget) btnSelectTarget.removeAttribute('disabled');
                    if (btnCleanerSelectTarget) btnCleanerSelectTarget.removeAttribute('disabled');
                } else {
                    if (btnSelectSource) btnSelectSource.setAttribute('disabled', 'true');
                    if (btnSelectTarget) btnSelectTarget.setAttribute('disabled', 'true');
                    if (btnCleanerSelectTarget) btnCleanerSelectTarget.setAttribute('disabled', 'true');
                }

                // Scan progress representation
                if (data.scanning) {
                    if (btnScanNow) btnScanNow.setAttribute('disabled', 'true');
                    
                    document.getElementById('empty-state').style.display = 'flex';
                    document.getElementById('table-container').style.display = 'none';
                    
                    document.getElementById('empty-state').innerHTML = `
                        <div class="empty-icon" style="animation: spin 2s linear infinite;">🔄</div>
                        <h3>Disk Taranıyor...</h3>
                        <p style="margin-top: 8px;">Dosyalar okunuyor ve tarihleri analiz ediliyor. Lütfen bekleyin.</p>
                        <div style="font-size: 15px; font-weight: 600; margin-top: 16px; color: var(--accent-secondary);">
                            ${data.processed_count} / ${data.total_count} dosya işlendi
                        </div>
                    `;
                }

                // Duplicate cleaner scan progress representation
                if (data.dup_scanning) {
                    document.getElementById('cleaner-empty-state').style.display = 'flex';
                    document.getElementById('duplicates-list-container').style.display = 'none';
                    document.getElementById('cleaner-actions-panel').style.display = 'none';
                    
                    document.getElementById('cleaner-empty-state').innerHTML = `
                        <div class="empty-icon" style="animation: spin 2s linear infinite;">🔄</div>
                        <h3>Çift Dosyalar Taranıyor...</h3>
                        <p style="margin-top: 8px;">Hedef dizindeki dosyaların MD5 imzaları ve boyutları analiz ediliyor.</p>
                        <div style="font-size: 15px; font-weight: 600; margin-top: 16px; color: var(--accent-secondary);">
                            ${data.processed_count} / ${data.total_count} dosya analiz edildi
                        </div>
                    `;
                }

                // Duplicate cleaner deleting progress representation
                if (data.dup_deleting) {
                    document.getElementById('cleaner-empty-state').style.display = 'flex';
                    document.getElementById('duplicates-list-container').style.display = 'none';
                    document.getElementById('cleaner-actions-panel').style.display = 'none';
                    
                    document.getElementById('cleaner-empty-state').innerHTML = `
                        <div class="empty-icon" style="animation: spin 2s linear infinite;">🗑️</div>
                        <h3>Kopyalar Siliniyor...</h3>
                        <p style="margin-top: 8px;">Seçilen çift kopyalar diskten temizleniyor.</p>
                        <div style="font-size: 15px; font-weight: 600; margin-top: 16px; color: var(--danger-color);">
                            ${data.processed_count} / ${data.total_count} dosya silindi
                        </div>
                    `;
                }

                // Organizing progress representation
                if (data.organizing) {
                    showProgressOverlay();
                    document.getElementById('success-alert-box').style.display = 'none';
                    document.getElementById('progress-title').textContent = 'Dosyalar Arşivleniyor...';
                    document.getElementById('progress-subtitle').textContent = data.current_file;
                    
                    const pct = data.total_count > 0 ? Math.round((data.processed_count / data.total_count) * 100) : 0;
                    document.getElementById('progress-percent').textContent = pct + '%';
                    document.getElementById('progress-bar').style.width = pct + '%';
                    document.getElementById('progress-details').textContent = `${data.processed_count} / ${data.total_count} dosya kopyalandı`;
                } else if (!data.organizing && document.getElementById('progress-overlay').classList.contains('active') && !data.scanning) {
                    // Organization just finished
                    const pct = 100;
                    document.getElementById('progress-percent').textContent = '100%';
                    document.getElementById('progress-bar').style.width = '100%';
                    document.getElementById('progress-details').textContent = `${data.total_count} / ${data.total_count} dosya kopyalandı`;
                    document.getElementById('progress-subtitle').textContent = 'Tamamlandı!';
                    document.getElementById('progress-title').textContent = 'Arşivleme Başarıyla Tamamlandı!';
                    document.getElementById('success-alert-box').style.display = 'block';
                }

                // If scan results are loaded on state change from scanning to not scanning
                if (!data.scanning && !data.organizing && fullResults.length === 0 && data.total_count > 0) {
                    loadResults();
                }

                // If duplicate scan or deletion just finished
                if ((lastDupScanning && !data.dup_scanning) || (lastDupDeleting && !data.dup_deleting)) {
                    loadDuplicates();
                }
                
                lastDupScanning = data.dup_scanning;
                lastDupDeleting = data.dup_deleting;

            } catch (err) {
                console.error("Status polling hatası: ", err);
            }
        }

        async function selectFolder(type) {
            try {
                const res = await fetch(`/api/select-${type}`, { method: 'POST' });
                pollStatus();
            } catch (err) {
                console.error("Klasör seçme hatası: ", err);
            }
        }

        async function startScan() {
            try {
                await fetch('/api/scan', { method: 'POST' });
                pollStatus();
            } catch (err) {
                console.error("Tarama başlatma hatası: ", err);
            }
        }

        async function startOrganizing() {
            try {
                await fetch('/api/organize', { method: 'POST' });
                pollStatus();
            } catch (err) {
                console.error("Kopyalama başlatma hatası: ", err);
            }
        }

        async function resetState() {
            try {
                await fetch('/api/reset', { method: 'POST' });
                fullResults = [];
                
                // Reset UI
                document.getElementById('scan-ops-card').style.display = 'none';
                document.getElementById('empty-state').style.display = 'flex';
                document.getElementById('table-container').style.display = 'none';
                document.getElementById('search-box').style.display = 'none';
                document.getElementById('filter-tabs').style.display = 'none';
                document.getElementById('preview-count-badge').style.display = 'none';
                
                document.getElementById('btn-select-source').removeAttribute('disabled');
                document.getElementById('btn-select-target').removeAttribute('disabled');
                const btnCleanerSelectTarget = document.getElementById('btn-cleaner-select-target');
                if (btnCleanerSelectTarget) btnCleanerSelectTarget.removeAttribute('disabled');
                
                // Restore default empty state HTML
                document.getElementById('empty-state').innerHTML = `
                    <div class="empty-icon">📂</div>
                    <h3>Henüz Tarama Yapılmadı</h3>
                    <p style="margin-top: 8px; max-width: 350px;">Klasör yollarını seçtikten sonra kaynak dizindeki fotoğraf ve videolar otomatik olarak taranıp burada listelenecektir.</p>
                    <div style="height: 24px;"></div>
                    <button class="btn" id="btn-scan-now" onclick="startScan()" style="width: auto; padding: 12px 28px;" disabled>Taramayı Başlat</button>
                `;
                pollStatus();
            } catch (err) {
                console.error("Reset hatası: ", err);
            }
        }

        async function loadResults() {
            try {
                const res = await fetch('/api/results');
                fullResults = await res.json();

                if (fullResults.length === 0) return;

                // Hide empty state
                document.getElementById('empty-state').style.display = 'none';
                document.getElementById('table-container').style.display = 'block';
                document.getElementById('search-box').style.display = 'block';
                document.getElementById('filter-tabs').style.display = 'flex';
                document.getElementById('preview-count-badge').style.display = 'inline-block';
                document.getElementById('scan-ops-card').style.display = 'block';

                document.getElementById('btn-select-source').removeAttribute('disabled');
                document.getElementById('btn-select-target').removeAttribute('disabled');
                const btnCleanerSelectTarget = document.getElementById('btn-cleaner-select-target');
                if (btnCleanerSelectTarget) btnCleanerSelectTarget.removeAttribute('disabled');

                // Calculate summary stats
                let totalSize = 0;
                let photoCount = 0;
                let videoCount = 0;

                fullResults.forEach(item => {
                    totalSize += item.file_size;
                    if (item.media_type === 'Fotoğraf') photoCount++;
                    else if (item.media_type === 'Video') videoCount++;
                });

                document.getElementById('stat-total-files').textContent = fullResults.length;
                document.getElementById('stat-total-size').textContent = formatBytes(totalSize, 1);
                document.getElementById('stat-photos').textContent = photoCount;
                document.getElementById('stat-videos').textContent = videoCount;
                document.getElementById('preview-count-badge').textContent = `${fullResults.length} dosya`;

                // Render Table & Chart
                renderTable();
                renderChart(photoCount, videoCount);

            } catch (err) {
                console.error("Sonuç yükleme hatası: ", err);
            }
        }

        function renderTable() {
            const tbody = document.getElementById('preview-tbody');
            tbody.innerHTML = '';

            const searchQuery = document.getElementById('search-box').value.toLowerCase();

            fullResults.forEach(item => {
                // Filter by media type
                if (mediaTypeFilter !== 'Tümü' && item.media_type !== mediaTypeFilter) return;

                // Filter by search query
                if (searchQuery && !item.filename.toLowerCase().includes(searchQuery)) return;

                const tr = document.createElement('tr');
                
                const tdName = document.createElement('td');
                tdName.textContent = item.filename;
                tdName.title = item.rel_source_path;
                tr.appendChild(tdName);

                const tdType = document.createElement('td');
                const badge = document.createElement('span');
                badge.className = `badge ${item.media_type === 'Fotoğraf' ? 'badge-photo' : 'badge-video'}`;
                badge.textContent = item.media_type;
                tdType.appendChild(badge);
                tr.appendChild(tdType);

                const tdDest = document.createElement('td');
                tdDest.textContent = item.dest_rel_path;
                tdDest.title = item.dest_rel_path;
                tr.appendChild(tdDest);

                const tdSource = document.createElement('td');
                const sourceBadge = document.createElement('span');
                sourceBadge.className = 'badge badge-source';
                sourceBadge.textContent = item.date_source;
                tdSource.appendChild(sourceBadge);
                tr.appendChild(tdSource);

                const tdSize = document.createElement('td');
                tdSize.textContent = formatBytes(item.file_size, 1);
                tr.appendChild(tdSize);

                tbody.appendChild(tr);
            });
        }

        function filterTable() {
            renderTable();
        }

        function setMediaTypeFilter(type) {
            mediaTypeFilter = type;
            
            // Toggle active tab class
            const tabs = document.querySelectorAll('.filter-tab');
            tabs.forEach(tab => {
                if (tab.textContent.includes(type) || (type === 'Tümü' && tab.textContent === 'Tümü')) {
                    tab.classList.add('active');
                } else {
                    tab.classList.remove('active');
                }
            });

            renderTable();
        }

        function renderChart(photos, videos) {
            const ctx = document.getElementById('typeChart').getContext('2d');
            
            if (typeChartInstance) {
                typeChartInstance.destroy();
            }

            typeChartInstance = new Chart(ctx, {
                type: 'doughnut',
                data: {
                    labels: ['Fotoğraf', 'Video'],
                    datasets: [{
                        data: [photos, videos],
                        backgroundColor: ['#6366f1', '#06b6d4'],
                        borderWidth: 1,
                        borderColor: '#1f2235'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            labels: {
                                color: '#9ca3af',
                                font: {
                                    family: 'Outfit'
                                }
                            },
                            position: 'bottom'
                        }
                    }
                }
            });
        }

        function showProgressOverlay() {
            document.getElementById('progress-overlay').classList.add('active');
        }

        function hideProgressOverlay() {
            document.getElementById('progress-overlay').classList.remove('active');
            resetState();
        }

        // Tab switching logic
        function switchTab(tabName) {
            document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
            document.querySelectorAll('.tab-view').forEach(view => view.classList.remove('active'));

            if (tabName === 'organizer') {
                document.getElementById('tab-organizer').classList.add('active');
                document.getElementById('organizer-view').classList.add('active');
            } else if (tabName === 'cleaner') {
                document.getElementById('tab-cleaner').classList.add('active');
                document.getElementById('cleaner-view').classList.add('active');
                pollStatus();
            }
        }

        // Duplicate Cleaner logic
        let duplicateGroups = [];

        async function startDuplicateScan() {
            const mode = document.getElementById('dup-mode-select').value;
            try {
                await fetch('/api/scan-duplicates', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ mode: mode })
                });
                pollStatus();
            } catch (err) {
                console.error("Çift dosya tarama başlatma hatası: ", err);
            }
        }

        async function loadDuplicates() {
            try {
                const res = await fetch('/api/duplicates');
                duplicateGroups = await res.json();

                renderDuplicates();
            } catch (err) {
                console.error("Çift dosya yükleme hatası: ", err);
            }
        }

        function renderDuplicates() {
            const container = document.getElementById('duplicates-list-container');
            const emptyState = document.getElementById('cleaner-empty-state');
            const statsCard = document.getElementById('dup-stats-card');
            const actionsPanel = document.getElementById('cleaner-actions-panel');

            container.innerHTML = '';

            if (duplicateGroups.length === 0) {
                emptyState.style.display = 'flex';
                emptyState.innerHTML = `
                    <div class="empty-icon">🎉</div>
                    <h3>Çift Dosya Bulunmadı</h3>
                    <p style="margin-top: 8px;">Harika! Hedef klasörünüzde birbirinin tıpatıp aynısı olan hiçbir kopya dosya bulunamadı.</p>
                `;
                statsCard.style.display = 'none';
                actionsPanel.style.display = 'none';
                container.style.display = 'none';
                return;
            }

            emptyState.style.display = 'none';
            container.style.display = 'block';
            statsCard.style.display = 'block';
            actionsPanel.style.display = 'flex';

            // Helper to format metadata details
            function formatMetaString(item) {
                let parts = [];
                parts.push(formatBytes(item.size, 1));
                if (item.exif_date) {
                    parts.push(`Çekim: ${item.exif_date}`);
                } else if (item.mtime) {
                    parts.push(`Değişim: ${item.mtime}`);
                }
                if (item.dimensions) {
                    parts.push(`Çözünürlük: ${item.dimensions}`);
                }
                if (item.camera) {
                    parts.push(`Cihaz: ${item.camera}`);
                }
                return parts.join(' | ');
            }

            duplicateGroups.forEach((group, index) => {
                const groupCard = document.createElement('div');
                groupCard.className = 'dup-group-card';

                // Header
                const header = document.createElement('div');
                header.className = 'dup-group-header';
                header.innerHTML = `
                    <div style="font-weight: 600; color: var(--text-primary);">Grup #${index + 1} - ${group.root_name.toUpperCase()}</div>
                    <div class="badge badge-source">${formatBytes(group.size, 1)}</div>
                `;
                groupCard.appendChild(header);

                // Master (Original)
                const master = document.createElement('div');
                master.className = 'dup-master-info';
                master.innerHTML = `
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 65%;">
                        🟢 <b>Orijinal (Korunacak):</b> ${group.master.rel_path}
                    </span>
                    <span style="font-size:11px; opacity:0.85; font-weight:500;">${formatMetaString(group.master)}</span>
                `;
                groupCard.appendChild(master);

                // Copies (Duplicates)
                group.copies.forEach((copy) => {
                    const row = document.createElement('div');
                    row.className = 'dup-copy-row';
                    row.style.flexDirection = 'column';
                    row.style.alignItems = 'flex-start';
                    row.style.gap = '4px';
                    row.style.padding = '10px 14px';
                    
                    const topRow = document.createElement('div');
                    topRow.style.display = 'flex';
                    topRow.style.alignItems = 'center';
                    topRow.style.width = '100%';
                    topRow.style.justifyContent = 'space-between';

                    const left = document.createElement('div');
                    left.style.display = 'flex';
                    left.style.alignItems = 'center';
                    left.style.overflow = 'hidden';
                    left.style.textOverflow = 'ellipsis';
                    left.style.whiteSpace = 'nowrap';
                    left.style.maxWidth = '85%';

                    const checkbox = document.createElement('input');
                    checkbox.type = 'checkbox';
                    checkbox.className = 'dup-copy-checkbox';
                    checkbox.dataset.path = copy.path;
                    checkbox.dataset.size = copy.size;
                    checkbox.checked = true; // Auto select duplicates for deletion by default
                    checkbox.onchange = updateCleanerStats;
                    
                    left.appendChild(checkbox);

                    const label = document.createElement('span');
                    label.innerHTML = `🔴 <b>Kopya:</b> ${copy.rel_path}`;
                    label.title = copy.path;
                    label.style.overflow = 'hidden';
                    label.style.textOverflow = 'ellipsis';
                    label.style.whiteSpace = 'nowrap';
                    left.appendChild(label);
                    
                    topRow.appendChild(left);
                    row.appendChild(topRow);

                    const metaRow = document.createElement('div');
                    metaRow.style.fontSize = '11px';
                    metaRow.style.color = 'var(--text-secondary)';
                    metaRow.style.paddingLeft = '28px'; // align with path text
                    metaRow.textContent = formatMetaString(copy);
                    row.appendChild(metaRow);

                    groupCard.appendChild(row);
                });

                container.appendChild(groupCard);
            });

            updateCleanerStats();
        }

        function selectAllCopies(checked) {
            document.querySelectorAll('.dup-copy-checkbox').forEach(cb => {
                cb.checked = checked;
            });
            updateCleanerStats();
        }

        function updateCleanerStats() {
            let selectedCount = 0;
            let savedBytes = 0;
            
            const checkboxes = document.querySelectorAll('.dup-copy-checkbox');
            checkboxes.forEach(cb => {
                if (cb.checked) {
                    selectedCount++;
                    savedBytes += parseInt(cb.dataset.size || '0');
                }
            });

            document.getElementById('stat-dup-groups').textContent = duplicateGroups.length;
            document.getElementById('stat-dup-files').textContent = selectedCount;
            document.getElementById('stat-dup-savings').textContent = formatBytes(savedBytes, 1);
        }

        async function deleteSelectedDuplicates() {
            const paths = [];
            document.querySelectorAll('.dup-copy-checkbox').forEach(cb => {
                if (cb.checked) {
                    paths.push(cb.dataset.path);
                }
            });

            if (paths.length === 0) {
                alert("Lütfen silmek istediğiniz en az bir kopya dosyayı seçin.");
                return;
            }

            if (!confirm(`Seçilen ${paths.length} adet kopya dosya diskten KALICI olarak silinecektir. Bu işlem geri alınamaz! Onaylıyor musunuz?`)) {
                return;
            }

            try {
                await fetch('/api/delete-duplicates', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ paths: paths })
                });
                pollStatus();
            } catch (err) {
                console.error("Silme hatası: ", err);
            }
        }
    </script>
    <style>
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
    </style>
</body>
</html>
"""

if __name__ == "__main__":
    # Start HTTP server in a thread
    server = ThreadingHTTPServer(('127.0.0.1', 8000), APIHandler)
    server_thread = threading.Thread(target=server.serve_forever)
    server_thread.daemon = True
    server_thread.start()
    
    print("Sunucu başlatıldı: http://127.0.0.1:8000")
    
    # Open browser
    webbrowser.open("http://127.0.0.1:8000")
    
    # Run the GUI loop on the main thread
    try:
        gui_thread_loop()
    except KeyboardInterrupt:
        print("Kapatılıyor...")
