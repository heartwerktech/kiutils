#!/usr/bin/env python3
import subprocess
import sys
from pathlib import Path
import shutil
import json
import re

def print_help():
    print("Usage: open-kicad [OPTIONS]")
    print()
    print("Opens the KiCad project file (.kicad_pro) found recursively from the current directory.")
    print()
    print("Options:")
    print("  -h, --help    Show this help message and exit")
    print()
    print("The script will:")
    print("  1. Search recursively for .kicad_pro files from the current directory")
    print("  2. Configure .kicad_prl to ensure schematic and layout windows are open")
    print("  3. Fix window positions to prevent off-screen windows")
    print("  4. Open the project file with KiCad (which reads .kicad_prl for window configuration)")
    print()
    print("KiCad executable is searched in:")
    print("  - PATH environment variable")
    print("  - /Applications/KiCad/KiCad.app/Contents/MacOS/kicad (macOS)")

def find_kicad_executable():
    """Find the main KiCad executable."""
    # Try PATH first
    kicad = shutil.which("kicad")
    if kicad:
        return kicad
    
    # Try macOS bundle location
    if sys.platform == "darwin":
        macos_path = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad")
        if macos_path.exists():
            return str(macos_path)
    
    return None

def is_project_open(project_file):
    """Check if the project is already open in KiCad."""
    project_path = project_file.resolve()
    project_path_str = str(project_path)
    
    # Check for lock files (KiCad creates these when files are open)
    project_dir = project_file.parent
    project_name = project_file.stem
    sch_lock = project_dir / f"~{project_name}.kicad_sch.lck"
    pcb_lock = project_dir / f"~{project_name}.kicad_pcb.lck"
    lock_files_exist = sch_lock.exists() or pcb_lock.exists()
    
    # Check running processes to see if this project file is already open
    kicad_process_running = False
    try:
        # Use pgrep on macOS/Linux, or ps on other systems
        if sys.platform == "darwin" or sys.platform.startswith("linux"):
            # Check for kicad processes with this project file
            result = subprocess.run(
                ["pgrep", "-fl", "kicad"],
                capture_output=True,
                text=True,
                timeout=2
            )
        else:
            result = subprocess.run(
                ["ps", "aux"],
                capture_output=True,
                text=True,
                timeout=2
            )
        
        if result.returncode == 0:
            for line in result.stdout.split('\n'):
                line_lower = line.lower()
                # Check if it's a kicad process and contains our project path
                if 'kicad' in line_lower and project_path_str in line:
                    kicad_process_running = True
                    break
    except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
        # If pgrep doesn't exist or times out, try ps as fallback
        try:
            result = subprocess.run(
                ["ps", "aux"],
                capture_output=True,
                text=True,
                timeout=2
            )
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    line_lower = line.lower()
                    if 'kicad' in line_lower and project_path_str in line:
                        kicad_process_running = True
                        break
        except Exception:
            pass  # If we can't check processes, continue anyway
    
    # Only trust lock files if KiCad is actually running
    # Stale lock files can exist after crashes or force-kills
    if kicad_process_running:
        return True
    
    # If lock files exist but no process is running, they're stale - clean them up
    if lock_files_exist:
        try:
            if sch_lock.exists():
                sch_lock.unlink()
            if pcb_lock.exists():
                pcb_lock.unlink()
        except Exception:
            pass  # If we can't delete, continue anyway
    
    return False

def get_reasonable_window_size():
    """Get reasonable default window size, trying to detect screen size if possible."""
    # Conservative defaults that work on most displays
    default_width = 900
    default_height = 700
    
    # Try to detect screen size on macOS
    if sys.platform == "darwin":
        try:
            # Use system_profiler to get display resolution
            result = subprocess.run(
                ["system_profiler", "SPDisplaysDataType"],
                capture_output=True,
                text=True,
                timeout=2
            )
            if result.returncode == 0:
                # Look for resolution in output (e.g., "Resolution: 2560 x 1440")
                match = re.search(r'Resolution:\s*(\d+)\s*x\s*(\d+)', result.stdout)
                if match:
                    screen_width = int(match.group(1))
                    screen_height = int(match.group(2))
                    # Use 70% of screen size, but cap at reasonable max
                    default_width = min(int(screen_width * 0.7), 1400)
                    default_height = min(int(screen_height * 0.7), 1000)
        except Exception:
            pass  # Fall back to defaults
    
    return default_width, default_height

def configure_project_files(prl_file, project_name, project_dir):
    """Configure .kicad_prl file to ensure schematic and PCB files are open."""
    try:
        # Read existing file or create new structure
        if prl_file.exists():
            with open(prl_file, 'r') as f:
                data = json.load(f)
        else:
            data = {}
        
        modified = False
        
        # Get reasonable default window size
        default_width, default_height = get_reasonable_window_size()
        
        # Maximum reasonable window size (to catch oversized windows)
        max_reasonable_width = 1600
        max_reasonable_height = 1200
        
        # Ensure project.files exists
        if "project" not in data:
            data["project"] = {}
        if "files" not in data["project"]:
            data["project"]["files"] = []
        
        files = data["project"]["files"]
        
        # Check for schematic and PCB files
        sch_file_name = f"{project_name}.kicad_sch"
        pcb_file_name = f"{project_name}.kicad_pcb"
        
        # Find existing entries
        sch_entry = None
        pcb_entry = None
        for file_info in files:
            if file_info.get("name") == sch_file_name:
                sch_entry = file_info
            elif file_info.get("name") == pcb_file_name:
                pcb_entry = file_info
        
        # Ensure schematic file is configured and open
        if sch_entry is None:
            sch_entry = {
                "name": sch_file_name,
                "open": True,
                "window": {
                    "display": 0,
                    "maximized": True,
                    "pos_x": 100,
                    "pos_y": 100,
                    "size_x": default_width,
                    "size_y": default_height
                }
            }
            files.append(sch_entry)
            modified = True
        elif not sch_entry.get("open", False):
            sch_entry["open"] = True
            modified = True
        
        # Ensure PCB file is configured and open
        if pcb_entry is None:
            pcb_entry = {
                "name": pcb_file_name,
                "open": True,
                "window": {
                    "display": 0,
                    "maximized": False,
                    "pos_x": 200,
                    "pos_y": 150,
                    "size_x": default_width,
                    "size_y": default_height
                }
            }
            files.append(pcb_entry)
            modified = True
        elif not pcb_entry.get("open", False):
            pcb_entry["open"] = True
            modified = True
        
        # Fix window positions and sizes for all files
        for file_info in files:
            if "window" in file_info:
                window = file_info["window"]
                pos_x = window.get("pos_x", 0)
                pos_y = window.get("pos_y", 0)
                size_x = window.get("size_x", 0)
                size_y = window.get("size_y", 0)
                
                window_fixed = False
                
                # Check if window is off-screen (any negative coordinates or very large values)
                # Also check if window extends beyond reasonable screen bounds
                is_off_screen = (pos_x < 0 or pos_y < 0 or 
                                pos_x > 10000 or pos_y > 10000 or
                                (pos_x + size_x) > (max_reasonable_width + 500) or
                                (pos_y + size_y) > (max_reasonable_height + 500))
                
                # Fix oversized windows
                is_oversized = (size_x > max_reasonable_width or size_x < 100 or
                               size_y > max_reasonable_height or size_y < 100)
                
                if is_off_screen or is_oversized:
                    # Reset to safe defaults
                    window["display"] = 0
                    window["pos_x"] = 100
                    window["pos_y"] = 100
                    window["size_x"] = default_width
                    window["size_y"] = default_height
                    # Don't maximize windows that were off-screen or oversized
                    if window.get("maximized", False) and (is_off_screen or is_oversized):
                        window["maximized"] = False
                    window_fixed = True
                
                if window_fixed:
                    modified = True
        
        if modified:
            with open(prl_file, 'w') as f:
                json.dump(data, f, indent=2)
            return True
    except Exception as e:
        print(f"Warning: Could not configure project files in {prl_file}: {e}", file=sys.stderr)
    
    return False

def main():
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg in ("-h", "--help"):
            print_help()
            sys.exit(0)
    cwd = Path.cwd()
    projects = sorted([p for p in cwd.rglob("*.kicad_pro") if ".kiri" not in p.parts])
    
    if not projects:
        print(f"Error: No .kicad_pro file found recursively in {cwd}", file=sys.stderr)
        try:
            input("\nPress Enter to exit...\n")
        except (EOFError, KeyboardInterrupt):
            pass
        sys.exit(1)
    
    project_file = projects[0]
    project_dir = project_file.parent
    
    # Check if project is already open
    if is_project_open(project_file):
        print(f"Project {project_file.name} is already open in KiCad.", file=sys.stderr)
        try:
            input("\nPress Enter to exit...")
        except (EOFError, KeyboardInterrupt):
            pass
        sys.exit(0)
    
    if len(projects) > 1:
        print(f"Found {len(projects)} project files, opening: {project_file.name}", file=sys.stderr)
    else:
        print(f"Opening project: {project_file.name}", file=sys.stderr)
    
    # Configure .kicad_prl file to ensure schematic and PCB are open
    project_name = project_file.stem
    prl_file = project_dir / f"{project_name}.kicad_prl"
    
    if configure_project_files(prl_file, project_name, project_dir):
        print("Configured project.", file=sys.stderr)
    
    # Find KiCad executable
    kicad_path = find_kicad_executable()
    if not kicad_path:
        print("Error: KiCad executable not found.", file=sys.stderr)
        print("Please ensure KiCad is installed or add it to your PATH.", file=sys.stderr)
        try:
            input("\nPress Enter to exit...")
        except (EOFError, KeyboardInterrupt):
            pass
        sys.exit(1)
    
    try:
        # Open the project file - KiCad will read .kicad_prl to determine which windows to open
        subprocess.Popen([kicad_path, str(project_file)])
    except Exception as e:
        print(f"Error: Failed to launch KiCad: {e}", file=sys.stderr)
        try:
            input("\nPress Enter to exit...")
        except (EOFError, KeyboardInterrupt):
            pass
        sys.exit(1)
    
    # Wait for user to press Enter before exiting
    try:
        input("\nPress Enter to exit...")
    except (EOFError, KeyboardInterrupt):
        pass  # Handle Ctrl+C or EOF gracefully

if __name__ == "__main__":
    main()


