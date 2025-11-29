#!/usr/bin/env python3
"""
Update Edge.Cuts in KiCad PCB file by:
1. Removing all existing Edge.Cuts graphics
2. Importing Edge.Cuts.dxf file with 0.2mm line width
"""

import sys
import os
import subprocess
import tempfile
import uuid
import math
from pathlib import Path
import re


def setup_kicad_python_path():
    """Add KiCad's Python site-packages to sys.path."""
    if sys.platform == "darwin":
        kicad_app = Path("/Applications/KiCad/KiCad.app")
        if kicad_app.exists():
            # Find Python framework and site-packages
            python_framework = kicad_app / "Contents" / "Frameworks" / "Python.framework"
            if python_framework.exists():
                # Look for Versions directory and find site-packages
                versions_dir = python_framework / "Versions"
                if versions_dir.exists():
                    # Try common Python versions: 3.11, 3.10, 3.9, etc.
                    for version in ["3.11", "3.10", "3.9", "3.8"]:
                        site_packages = versions_dir / version / "lib" / f"python{version}" / "site-packages"
                        if site_packages.exists():
                            if str(site_packages) not in sys.path:
                                sys.path.insert(0, str(site_packages))
                            return  # Found it, we're done
                    
                    # Fallback: search all version directories
                    for version_dir in versions_dir.iterdir():
                        if version_dir.is_dir():
                            site_packages = version_dir / "lib" / f"python{version_dir.name}" / "site-packages"
                            if site_packages.exists():
                                if str(site_packages) not in sys.path:
                                    sys.path.insert(0, str(site_packages))
                                return
    
    # Also try common Linux paths
    linux_paths = [
        "/usr/lib/kicad/lib/python3/dist-packages",
        "/usr/local/lib/kicad/lib/python3/dist-packages",
    ]
    for path in linux_paths:
        if os.path.exists(path) and path not in sys.path:
            sys.path.insert(0, path)


def find_dxf_file(start_dir: Path) -> Path | None:
    """Find Edge.Cuts.dxf file in the current directory."""
    dxf_file = start_dir / "Edge.Cuts.dxf"
    if dxf_file.exists():
        return dxf_file
    return None


def find_pcb_file(start_dir: Path) -> Path | None:
    """Find .kicad_pcb file in the current directory."""
    pcb_files = list(start_dir.glob("*.kicad_pcb"))
    if pcb_files:
        return pcb_files[0]
    return None


def find_matching_paren(text: str, start_pos: int) -> int:
    """Find matching closing parenthesis for opening paren at start_pos."""
    depth = 0
    i = start_pos
    in_string = False
    escape_next = False
    
    while i < len(text):
        char = text[i]
        
        if escape_next:
            escape_next = False
            i += 1
            continue
        
        if char == '\\':
            escape_next = True
            i += 1
            continue
        
        if char == '"' and not escape_next:
            in_string = not in_string
            i += 1
            continue
        
        if in_string:
            i += 1
            continue
        
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth == 0:
                return i
        
        i += 1
    
    return -1


def remove_edge_cuts_graphics(pcb_content: str) -> str:
    """Remove all graphics items on Edge.Cuts layer from PCB file content."""
    # Edge.Cuts graphics can be: gr_line, gr_arc, gr_circle, gr_poly, gr_rect, gr_curve
    # They have (layer "Edge.Cuts") in them
    
    result = []
    removed_uuids = set()  # Track UUIDs of removed items
    i = 0
    
    while i < len(pcb_content):
        # Look for graphics item start: (gr_line, (gr_arc, etc.
        # Check for any graphics item type
        if i < len(pcb_content) - 3 and pcb_content[i] == '(' and pcb_content[i+1:i+3] == 'gr':
            # Check if it's a graphics item - match (gr_ followed by word characters
            match = re.match(r'\(gr_\w+', pcb_content[i:])
            if match:
                # Find the matching closing parenthesis for the entire graphics item
                end_pos = find_matching_paren(pcb_content, i)
                if end_pos == -1:
                    # Malformed, skip this character
                    result.append(pcb_content[i])
                    i += 1
                    continue
                
                # Extract the graphics item block
                graphics_block = pcb_content[i:end_pos + 1]
                
                # Check if it's on Edge.Cuts layer
                # Handle various formats: (layer "Edge.Cuts"), (layer Edge.Cuts), etc.
                # Use a more flexible pattern that handles whitespace and newlines
                layer_patterns = [
                    r'\(layer\s+"Edge\.Cuts"\)',
                    r"\(layer\s+'Edge\.Cuts'\)",
                    r'\(layer\s+Edge\.Cuts\)',
                    r'\(layer\s+"Edge\.Cuts"',
                    r"\(layer\s+'Edge\.Cuts'",
                    r'\(layer\s+Edge\.Cuts',
                    r'\(layer\s*"Edge\.Cuts"\)',
                    r'\(layer\s*"Edge\.Cuts"',
                    r'\(layer\s*Edge\.Cuts\)',
                    r'\(layer\s*Edge\.Cuts',
                ]
                
                # Check if any pattern matches (using DOTALL to handle newlines)
                is_edge_cuts = any(re.search(pattern, graphics_block, re.DOTALL) for pattern in layer_patterns)
                
                if is_edge_cuts:
                    # Extract UUID from this block for group cleanup
                    uuid_match = re.search(r'\(uuid\s+"([^"]+)"\)', graphics_block)
                    if uuid_match:
                        removed_uuids.add(uuid_match.group(1))
                    # Skip this block (don't add it to result)
                    i = end_pos + 1
                    continue
                else:
                    # Keep this block
                    result.append(graphics_block)
                    i = end_pos + 1
                    continue
        
        result.append(pcb_content[i])
        i += 1
    
    # Now clean up groups that reference removed Edge.Cuts items
    cleaned_content = ''.join(result)
    
    if removed_uuids:
        # Process groups to remove references to deleted UUIDs
        result2 = []
        i = 0
        
        while i < len(cleaned_content):
            # Look for group definitions
            if i < len(cleaned_content) - 5 and cleaned_content[i:i+6] == '(group':
                # Find the matching closing parenthesis for the group
                end_pos = find_matching_paren(cleaned_content, i)
                if end_pos == -1:
                    result2.append(cleaned_content[i])
                    i += 1
                    continue
                
                group_block = cleaned_content[i:end_pos + 1]
                
                # Extract all UUIDs from the members list
                members_match = re.search(r'\(members\s+([^)]+)\)', group_block, re.DOTALL)
                if members_match:
                    members_text = members_match.group(1)
                    # Extract all UUIDs
                    member_uuids = re.findall(r'"([^"]+)"', members_text)
                    
                    # Filter out removed UUIDs
                    remaining_uuids = [uuid for uuid in member_uuids if uuid not in removed_uuids]
                    
                    if len(remaining_uuids) == 0:
                        # Group is now empty, remove it entirely
                        i = end_pos + 1
                        continue
                    elif len(remaining_uuids) < len(member_uuids):
                        # Some UUIDs were removed, update the group
                        # Rebuild the members list with proper formatting (8 per line)
                        members_lines = []
                        members_per_line = 8
                        for idx, uuid_val in enumerate(remaining_uuids):
                            if idx % members_per_line == 0:
                                members_lines.append('')
                            members_lines[-1] += f' "{uuid_val}"'
                        
                        # Format members with proper indentation
                        members_text = '\n\t\t\t'.join([line.strip() for line in members_lines if line.strip()])
                        new_members = f'(members\n\t\t\t{members_text}\n\t\t)'
                        group_block = re.sub(r'\(members\s+[^)]+\)', new_members, group_block, flags=re.DOTALL)
                        result2.append(group_block)
                        i = end_pos + 1
                        continue
                
                # Keep the group as-is
                result2.append(group_block)
                i = end_pos + 1
                continue
            
            result2.append(cleaned_content[i])
            i += 1
        
        return ''.join(result2)
    
    return cleaned_content


def find_kicad_python() -> str | None:
    """Find KiCad's bundled Python interpreter."""
    if sys.platform == "darwin":
        kicad_app = Path("/Applications/KiCad/KiCad.app")
        if kicad_app.exists():
            python_framework = kicad_app / "Contents" / "Frameworks" / "Python.framework"
            if python_framework.exists():
                versions_dir = python_framework / "Versions"
                if versions_dir.exists():
                    # Search all version directories
                    for version_dir in versions_dir.iterdir():
                        if version_dir.is_dir():
                            bin_dir = version_dir / "bin"
                            if bin_dir.exists():
                                # Try versioned python (e.g., python3.9)
                                versioned_python = bin_dir / f"python{version_dir.name}"
                                if versioned_python.exists() and versioned_python.is_file():
                                    return str(versioned_python)
                                # Try python3
                                python3_bin = bin_dir / "python3"
                                if python3_bin.exists() and python3_bin.is_file():
                                    return str(python3_bin)
                                # Try python
                                python_bin = bin_dir / "python"
                                if python_bin.exists() and python_bin.is_file():
                                    return str(python_bin)
    return None


def transform_y(y: float, y_offset: float = 220.0) -> float:
    """Transform Y coordinate: flip Y-axis and add offset."""
    return y_offset - y


def parse_dxf_and_add_graphics(pcb_file: Path, dxf_file: Path, y_offset: float = 220.0) -> bool:
    """Parse DXF file and add graphics items directly to PCB file."""
    try:
        dxf_content = dxf_file.read_text(encoding='utf-8', errors='ignore')
    except Exception as e:
        print(f"Error reading DXF file: {e}", file=sys.stderr)
        return False
    
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        return False
    
    # Parse DXF entities (basic parser for LINE, ARC, CIRCLE, LWPOLYLINE)
    graphics_items = []
    item_uuids = []  # Store UUIDs for grouping
    lines = dxf_content.split('\n')
    i = 0
    
    while i < len(lines):
        line = lines[i].strip()
        if line == 'LINE':
            # Parse LINE entity
            x1, y1, x2, y2 = None, None, None, None
            i += 1
            while i < len(lines) and lines[i].strip() != '0':
                code = lines[i].strip()
                i += 1
                if i >= len(lines):
                    break
                value = lines[i].strip()
                i += 1
                if code == '10':  # Start X
                    x1 = float(value)
                elif code == '20':  # Start Y
                    y1 = float(value)
                elif code == '11':  # End X
                    x2 = float(value)
                elif code == '21':  # End Y
                    y2 = float(value)
            
            if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
                # Transform Y coordinates (flip and offset)
                y1_transformed = transform_y(y1, y_offset)
                y2_transformed = transform_y(y2, y_offset)
                item_uuid = str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_line item
                graphics_items.append(f'''\t(gr_line
\t\t(start {x1:.6f} {y1_transformed:.6f})
\t\t(end {x2:.6f} {y2_transformed:.6f})
\t\t(stroke
\t\t\t(width 0.2)
\t\t\t(type default)
\t\t)
\t\t(layer "Edge.Cuts")
\t\t(uuid "{item_uuid}")
\t)''')
        
        elif line == 'ARC':
            # Parse ARC entity
            cx, cy, radius, start_angle, end_angle = None, None, None, None, None
            i += 1
            while i < len(lines) and lines[i].strip() != '0':
                code = lines[i].strip()
                i += 1
                if i >= len(lines):
                    break
                value = lines[i].strip()
                i += 1
                if code == '10':  # Center X
                    cx = float(value)
                elif code == '20':  # Center Y
                    cy = float(value)
                elif code == '40':  # Radius
                    radius = float(value)
                elif code == '50':  # Start angle
                    start_angle = float(value)
                elif code == '51':  # End angle
                    end_angle = float(value)
            
            if cx is not None and cy is not None and radius is not None and start_angle is not None and end_angle is not None:
                # Transform center Y coordinate
                cy_transformed = transform_y(cy, y_offset)
                # Convert angles from degrees to radians
                # For Y-axis flip: negate angles and add 180 degrees, or use (180 - angle)
                # Actually simpler: calculate endpoints in original space, then transform Y
                start_rad = math.radians(start_angle)
                end_rad = math.radians(end_angle)
                # Calculate endpoints in original coordinate system
                x1_orig = cx + radius * math.cos(start_rad)
                y1_orig = cy + radius * math.sin(start_rad)
                x2_orig = cx + radius * math.cos(end_rad)
                y2_orig = cy + radius * math.sin(end_rad)
                # Transform Y coordinates
                x1 = x1_orig
                y1 = transform_y(y1_orig, y_offset)
                x2 = x2_orig
                y2 = transform_y(y2_orig, y_offset)
                # Calculate mid point
                mid_angle = (start_angle + end_angle) / 2
                mid_rad = math.radians(mid_angle)
                mid_x_orig = cx + radius * math.cos(mid_rad)
                mid_y_orig = cy + radius * math.sin(mid_rad)
                mid_x = mid_x_orig
                mid_y = transform_y(mid_y_orig, y_offset)
                
                item_uuid = str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_arc item
                graphics_items.append(f'''\t(gr_arc
\t\t(start {x1:.6f} {y1:.6f})
\t\t(mid {mid_x:.6f} {mid_y:.6f})
\t\t(end {x2:.6f} {y2:.6f})
\t\t(stroke
\t\t\t(width 0.2)
\t\t\t(type default)
\t\t)
\t\t(layer "Edge.Cuts")
\t\t(uuid "{item_uuid}")
\t)''')
        
        elif line == 'CIRCLE':
            # Parse CIRCLE entity
            cx, cy, radius = None, None, None
            i += 1
            while i < len(lines) and lines[i].strip() != '0':
                code = lines[i].strip()
                i += 1
                if i >= len(lines):
                    break
                value = lines[i].strip()
                i += 1
                if code == '10':  # Center X
                    cx = float(value)
                elif code == '20':  # Center Y
                    cy = float(value)
                elif code == '40':  # Radius
                    radius = float(value)
            
            if cx is not None and cy is not None and radius is not None:
                # Transform center Y coordinate
                cy_transformed = transform_y(cy, y_offset)
                item_uuid = str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_circle item
                graphics_items.append(f'''\t(gr_circle
\t\t(center {cx:.6f} {cy_transformed:.6f})
\t\t(end {cx + radius:.6f} {cy_transformed:.6f})
\t\t(stroke
\t\t\t(width 0.2)
\t\t\t(type default)
\t\t)
\t\t(layer "Edge.Cuts")
\t\t(uuid "{item_uuid}")
\t)''')
        
        elif line == 'LWPOLYLINE':
            # Parse LWPOLYLINE entity
            points = []
            closed = False
            i += 1
            while i < len(lines) and lines[i].strip() != '0':
                code = lines[i].strip()
                i += 1
                if i >= len(lines):
                    break
                value = lines[i].strip()
                i += 1
                if code == '90':  # Number of vertices
                    num_vertices = int(value)
                elif code == '70':  # Flags (1 = closed)
                    closed = (int(value) & 1) != 0
                elif code == '10':  # X coordinate
                    x = float(value)
                    # Look for corresponding Y
                    if i < len(lines):
                        next_code = lines[i].strip()
                        i += 1
                        if i < len(lines) and next_code == '20':
                            y = float(lines[i].strip())
                            i += 1
                            points.append((x, y))
            
            # Create gr_line items for each segment
            if len(points) > 1:
                for j in range(len(points) - 1):
                    x1, y1 = points[j]
                    x2, y2 = points[j + 1]
                    # Transform Y coordinates
                    y1_transformed = transform_y(y1, y_offset)
                    y2_transformed = transform_y(y2, y_offset)
                    item_uuid = str(uuid.uuid4())
                    item_uuids.append(item_uuid)
                    graphics_items.append(f'''\t(gr_line
\t\t(start {x1:.6f} {y1_transformed:.6f})
\t\t(end {x2:.6f} {y2_transformed:.6f})
\t\t(stroke
\t\t\t(width 0.2)
\t\t\t(type default)
\t\t)
\t\t(layer "Edge.Cuts")
\t\t(uuid "{item_uuid}")
\t)''')
                # Close the polyline if needed
                if closed and len(points) > 2:
                    x1, y1 = points[-1]
                    x2, y2 = points[0]
                    # Transform Y coordinates
                    y1_transformed = transform_y(y1, y_offset)
                    y2_transformed = transform_y(y2, y_offset)
                    item_uuid = str(uuid.uuid4())
                    item_uuids.append(item_uuid)
                    graphics_items.append(f'''\t(gr_line
\t\t(start {x1:.6f} {y1_transformed:.6f})
\t\t(end {x2:.6f} {y2_transformed:.6f})
\t\t(stroke
\t\t\t(width 0.2)
\t\t\t(type default)
\t\t)
\t\t(layer "Edge.Cuts")
\t\t(uuid "{item_uuid}")
\t)''')
        
        i += 1
    
    if not graphics_items:
        print("Warning: No graphics entities found in DXF file.", file=sys.stderr)
        return False
    
    # Create group containing all imported items
    group_uuid = str(uuid.uuid4())
    # Format UUIDs for group members (wrap to multiple lines if many items)
    members_text = '\t\t(members'
    members_per_line = 8
    for idx, item_uuid in enumerate(item_uuids):
        if idx % members_per_line == 0:
            members_text += '\n\t\t\t'
        members_text += f' "{item_uuid}"'
    members_text += '\n\t\t)'
    
    group_item = f'''\t(group ""
\t\t(uuid "{group_uuid}")
{members_text}
\t)'''
    
    # Find where to insert graphics items (before the closing parenthesis of the main kicad_pcb structure)
    # Look for the last graphics item or the end of the file
    insert_pos = pcb_content.rfind('\n)')
    if insert_pos == -1:
        insert_pos = len(pcb_content) - 1
    
    # Insert graphics items and group
    graphics_text = '\n' + '\n'.join(graphics_items) + '\n' + group_item + '\n'
    pcb_content = pcb_content[:insert_pos] + graphics_text + pcb_content[insert_pos:]
    
    # Write back
    try:
        pcb_file.write_text(pcb_content, encoding='utf-8')
        print(f"Added {len(graphics_items)} graphics items from DXF file and grouped them.", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        return False


def import_dxf_using_api(pcb_file: Path, dxf_file: Path) -> bool:
    """Import DXF file using KiCad's Python API."""
    # First try using KiCad's bundled Python interpreter
    kicad_python = find_kicad_python()
    if kicad_python:
        # Create a temporary Python script to do the import
        script_content = f'''
import sys
import pcbnew

# Initialize wxApp (required for some KiCad operations)
try:
    import wx
    if not wx.GetApp():
        app = wx.App(False)
except:
    pass

# Load the board
board = pcbnew.LoadBoard(r"{pcb_file}")

if board is None:
    print("Error: Failed to load board", file=sys.stderr)
    sys.exit(1)

# Import DXF file using DXF_IMPORT_PLUGIN
# 0.2mm line width
try:
    dxf_importer = pcbnew.DXF_IMPORT_PLUGIN(board)
    dxf_importer.SetBrdLayer(pcbnew.Edge_Cuts)
    dxf_importer.SetDefaultLineWidthMM(0.2)
    dxf_importer.ImportDXF(r"{dxf_file}")
except Exception as e:
    print(f"Error importing DXF: {{e}}", file=sys.stderr)
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Save the board
try:
    pcbnew.SaveBoard(r"{pcb_file}", board)
    print("Successfully imported DXF file.", file=sys.stderr)
except Exception as e:
    print(f"Error saving board: {{e}}", file=sys.stderr)
    import traceback
    traceback.print_exc()
    sys.exit(1)
'''
        try:
            with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
                f.write(script_content)
                temp_script = f.name
            
            # Run the script using KiCad's Python
            result = subprocess.run(
                [kicad_python, temp_script],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            # Clean up temp file
            try:
                os.unlink(temp_script)
            except:
                pass
            
            if result.returncode == 0:
                if result.stderr:
                    print(result.stderr, file=sys.stderr)
                return True
            else:
                if result.stderr:
                    print(result.stderr, file=sys.stderr)
                if result.stdout:
                    print(result.stdout, file=sys.stderr)
                return False
        except Exception as e:
            print(f"Error running KiCad Python: {e}", file=sys.stderr)
            return False
    
    # Fallback: try importing directly (might work if libraries are in path)
    setup_kicad_python_path()
    
    try:
        import pcbnew
        
        # Load the board
        board = pcbnew.LoadBoard(str(pcb_file))
        
        if board is None:
            print(f"Error: Failed to load board from {pcb_file}", file=sys.stderr)
            return False
        
        # Import DXF file
        # Parameters: board, dxf_file_path, scale, line_width, layer_id
        # 0.2mm line width
        line_width = pcbnew.FromMM(0.2)
        layer_id = pcbnew.Edge_Cuts
        
        try:
            pcbnew.ImportDXF(board, str(dxf_file), 1.0, line_width, layer_id)
        except Exception as e:
            print(f"Error importing DXF: {e}", file=sys.stderr)
            return False
        
        # Save the board
        try:
            pcbnew.SaveBoard(str(pcb_file), board)
            return True
        except Exception as e:
            print(f"Error saving board: {e}", file=sys.stderr)
            return False
            
    except ImportError as e:
        print(f"Warning: pcbnew module not available. KiCad Python API not found.", file=sys.stderr)
        print(f"Import error: {e}", file=sys.stderr)
        print(f"Python path: {sys.path}", file=sys.stderr)
        return False
    except Exception as e:
        print(f"Error using KiCad API: {e}", file=sys.stderr)
        return False


def main():
    """Main function."""
    # Get current directory
    current_dir = Path.cwd()
    
    # Find DXF file
    dxf_file = find_dxf_file(current_dir)
    if not dxf_file:
        print(f"Error: Edge.Cuts.dxf not found in {current_dir}", file=sys.stderr)
        sys.exit(1)
    
    print(f"Found DXF file: {dxf_file}", file=sys.stderr)
    
    # Find PCB file
    pcb_file = find_pcb_file(current_dir)
    if not pcb_file:
        print(f"Error: .kicad_pcb file not found in {current_dir}", file=sys.stderr)
        sys.exit(1)
    
    print(f"Found PCB file: {pcb_file}", file=sys.stderr)
    
    # Step 1: Remove all Edge.Cuts graphics from PCB file
    print("Removing existing Edge.Cuts graphics...", file=sys.stderr)
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Remove Edge.Cuts graphics
    cleaned_content = remove_edge_cuts_graphics(pcb_content)
    
    # Write back the cleaned content
    try:
        pcb_file.write_text(cleaned_content, encoding='utf-8')
        print("Removed Edge.Cuts graphics from PCB file.", file=sys.stderr)
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Step 2: Import DXF file
    print(f"Importing {dxf_file} to Edge.Cuts layer with 0.2mm line width...", file=sys.stderr)
    
    # Try using KiCad API first, fallback to direct DXF parsing
    if import_dxf_using_api(pcb_file, dxf_file):
        print("Successfully imported DXF file using KiCad API.", file=sys.stderr)
        sys.exit(0)
    else:
        print("KiCad API not available, using direct DXF parsing...", file=sys.stderr)
        if parse_dxf_and_add_graphics(pcb_file, dxf_file, y_offset=220.0):
            print("Successfully imported DXF file.", file=sys.stderr)
            sys.exit(0)
        else:
            print("Error: Failed to import DXF file.", file=sys.stderr)
            sys.exit(1)


if __name__ == '__main__':
    main()
