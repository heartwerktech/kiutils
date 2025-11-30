#!/usr/bin/env python3
"""
Update DXF graphics in KiCad PCB file by:
1. Removing all existing graphics on specified layers
2. Importing DXF files (Edge.Cuts.dxf and User.Drawings.dxf)
   - Each creates its own group
3. If Traces.dxf exists:
   - Removing previously imported Traces graphics from copper layers
   - Importing it to all 4 copper layers (F.Cu, In1.Cu, In2.Cu, B.Cu)
   - Grouping all Traces imports together in a single master group
4. Applying Y-axis flip and offset (220mm) to all imported graphics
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


def find_dxf_file(start_dir: Path, filename: str) -> Path | None:
    """Find DXF file with given filename in the current directory."""
    dxf_file = start_dir / filename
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


def remove_layer_graphics(pcb_content: str, layer_name: str) -> str:
    """Remove all graphics items on specified layer from PCB file content."""
    # Graphics can be: gr_line, gr_arc, gr_circle, gr_poly, gr_rect, gr_curve
    # They have (layer "LayerName") in them
    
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
                
                # Check if it's on the specified layer
                # Handle various formats: (layer "LayerName"), (layer LayerName), etc.
                # Use a more flexible pattern that handles whitespace and newlines
                # Escape special regex characters in layer name
                layer_escaped = re.escape(layer_name)
                layer_patterns = [
                    rf'\(layer\s+"{layer_escaped}"\)',
                    rf"\(layer\s+'{layer_escaped}'\)",
                    rf'\(layer\s+{layer_escaped}\)',
                    rf'\(layer\s+"{layer_escaped}"',
                    rf"\(layer\s+'{layer_escaped}'",
                    rf'\(layer\s+{layer_escaped}',
                    rf'\(layer\s*"{layer_escaped}"\)',
                    rf'\(layer\s*"{layer_escaped}"',
                    rf'\(layer\s*{layer_escaped}\)',
                    rf'\(layer\s*{layer_escaped}',
                ]
                
                # Check if any pattern matches (using DOTALL to handle newlines)
                is_target_layer = any(re.search(pattern, graphics_block, re.DOTALL) for pattern in layer_patterns)
                
                if is_target_layer:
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
    
    # Now clean up groups that reference removed items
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


def generate_traces_uuid() -> str:
    """Generate a UUID with a specific prefix pattern to identify Traces imports."""
    # Use a namespace UUID (v5) with a fixed namespace to create identifiable UUIDs
    # We'll use a simple prefix approach: create UUID and prepend a marker
    # Actually, better: use UUID v5 with a fixed namespace UUID for traces
    namespace_uuid = uuid.UUID('12345678-1234-5678-1234-567812345678')  # Fixed namespace for traces
    unique_id = str(uuid.uuid4())
    # Create a deterministic UUID based on the unique_id
    traces_uuid = str(uuid.uuid5(namespace_uuid, unique_id))
    return traces_uuid


def parse_dxf_and_add_graphics(pcb_file: Path, dxf_file: Path, layer_name: str, y_offset: float = 220.0, create_group: bool = True, line_width: float = 0.2, is_traces: bool = False) -> tuple[bool, list[str]]:
    """Parse DXF file and add graphics items directly to PCB file.
    
    Args:
        pcb_file: Path to PCB file
        dxf_file: Path to DXF file
        layer_name: Layer name to import to
        y_offset: Y-axis offset for coordinate transformation
        create_group: Whether to create a group for imported items
        line_width: Line width in mm (default 0.2mm)
        is_traces: If True, use special UUID generation for Traces identification
    
    Returns:
        tuple: (success: bool, uuids: list[str]) - List of UUIDs of created items
    """
    try:
        dxf_content = dxf_file.read_text(encoding='utf-8', errors='ignore')
    except Exception as e:
        print(f"Error reading DXF file: {e}", file=sys.stderr)
        return False, []
    
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        return False, []
    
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
                item_uuid = generate_traces_uuid() if is_traces else str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_line item
                graphics_items.append(f'''\t(gr_line
    \t\t(start {x1:.6f} {y1_transformed:.6f})
    \t\t(end {x2:.6f} {y2_transformed:.6f})
    \t\t(stroke
    \t\t\t(width {line_width})
    \t\t\t(type default)
    \t\t)
    \t\t(layer "{layer_name}")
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
                
                item_uuid = generate_traces_uuid() if is_traces else str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_arc item
                graphics_items.append(f'''\t(gr_arc
    \t\t(start {x1:.6f} {y1:.6f})
    \t\t(mid {mid_x:.6f} {mid_y:.6f})
    \t\t(end {x2:.6f} {y2:.6f})
    \t\t(stroke
    \t\t\t(width {line_width})
    \t\t\t(type default)
    \t\t)
    \t\t(layer "{layer_name}")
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
                item_uuid = generate_traces_uuid() if is_traces else str(uuid.uuid4())
                item_uuids.append(item_uuid)
                # Create gr_circle item
                graphics_items.append(f'''\t(gr_circle
    \t\t(center {cx:.6f} {cy_transformed:.6f})
    \t\t(end {cx + radius:.6f} {cy_transformed:.6f})
    \t\t(stroke
    \t\t\t(width {line_width})
    \t\t\t(type default)
    \t\t)
    \t\t(layer "{layer_name}")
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
                    item_uuid = generate_traces_uuid() if is_traces else str(uuid.uuid4())
                    item_uuids.append(item_uuid)
                    graphics_items.append(f'''\t(gr_line
    \t\t(start {x1:.6f} {y1_transformed:.6f})
    \t\t(end {x2:.6f} {y2_transformed:.6f})
    \t\t(stroke
    \t\t\t(width {line_width})
    \t\t\t(type default)
    \t\t)
    \t\t(layer "{layer_name}")
    \t\t(uuid "{item_uuid}")
    \t)''')
                # Close the polyline if needed
                if closed and len(points) > 2:
                    x1, y1 = points[-1]
                    x2, y2 = points[0]
                    # Transform Y coordinates
                    y1_transformed = transform_y(y1, y_offset)
                    y2_transformed = transform_y(y2, y_offset)
                    item_uuid = generate_traces_uuid() if is_traces else str(uuid.uuid4())
                    item_uuids.append(item_uuid)
                    graphics_items.append(f'''\t(gr_line
    \t\t(start {x1:.6f} {y1_transformed:.6f})
    \t\t(end {x2:.6f} {y2_transformed:.6f})
    \t\t(stroke
    \t\t\t(width {line_width})
    \t\t\t(type default)
    \t\t)
    \t\t(layer "{layer_name}")
    \t\t(uuid "{item_uuid}")
    \t)''')
        
        i += 1
    
    if not graphics_items:
        print("Warning: No graphics entities found in DXF file.", file=sys.stderr)
        return False, []
    
    # Create group containing all imported items (if requested)
    group_item = ''
    if create_group:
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
    \t\t(locked yes)
{members_text}
    \t)'''
    
    # Find where to insert graphics items (before the closing parenthesis of the main kicad_pcb structure)
    # Look for the last graphics item or the end of the file
    insert_pos = pcb_content.rfind('\n)')
    if insert_pos == -1:
        insert_pos = len(pcb_content) - 1
    
    # Insert graphics items and optionally group
    if create_group:
        graphics_text = '\n' + '\n'.join(graphics_items) + '\n' + group_item + '\n'
    else:
        graphics_text = '\n' + '\n'.join(graphics_items) + '\n'
    pcb_content = pcb_content[:insert_pos] + graphics_text + pcb_content[insert_pos:]
    
    # Write back
    try:
        pcb_file.write_text(pcb_content, encoding='utf-8')
        if create_group:
            print(f"Added {len(graphics_items)} graphics items from DXF file and grouped them.", file=sys.stderr)
        else:
            print(f"Added {len(graphics_items)} graphics items from DXF file.", file=sys.stderr)
        return True, item_uuids
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        return False, []


def import_dxf_using_api(pcb_file: Path, dxf_file: Path, layer_name: str, line_width: float = 0.2) -> bool:
    """Import DXF file using KiCad's Python API.
    
    Args:
        pcb_file: Path to PCB file
        dxf_file: Path to DXF file
        layer_name: Layer name to import to
        line_width: Line width in mm (default 0.2mm)
    """
    # First try using KiCad's bundled Python interpreter
    kicad_python = find_kicad_python()
    if kicad_python:
        # Create a temporary Python script to do the import
        # Escape layer_name for use in Python string
        layer_name_escaped = layer_name.replace('"', '\\"')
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
try:
    dxf_importer = pcbnew.DXF_IMPORT_PLUGIN(board)
    # Map layer name to KiCad layer constant
    layer_map = {{
        "Edge.Cuts": pcbnew.Edge_Cuts,
        "Dwgs.User": pcbnew.Dwgs_User,
        "F.Cu": pcbnew.F_Cu,
        "In1.Cu": pcbnew.In1_Cu,
        "In2.Cu": pcbnew.In2_Cu,
        "B.Cu": pcbnew.B_Cu,
    }}
    # Try direct mapping first
    layer_id = layer_map.get("{layer_name_escaped}")
    if layer_id is None:
        # Fallback: try to get layer ID by name
        try:
            layer_id = board.GetLayerID("{layer_name_escaped}")
        except:
            layer_id = pcbnew.Edge_Cuts
    dxf_importer.SetBrdLayer(layer_id)
    dxf_importer.SetDefaultLineWidthMM({line_width:.3f})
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
        line_width_mm = pcbnew.FromMM(line_width)
        # Map layer name to KiCad layer constant
        layer_map = {
            "Edge.Cuts": pcbnew.Edge_Cuts,
            "Dwgs.User": pcbnew.Dwgs_User,
            "F.Cu": pcbnew.F_Cu,
            "In1.Cu": pcbnew.In1_Cu,
            "In2.Cu": pcbnew.In2_Cu,
            "B.Cu": pcbnew.B_Cu,
        }
        # Try direct mapping first
        layer_id = layer_map.get(layer_name)
        if layer_id is None:
            # Fallback: try to get layer ID by name
            try:
                layer_id = board.GetLayerID(layer_name)
            except:
                layer_id = pcbnew.Edge_Cuts
        
        try:
            pcbnew.ImportDXF(board, str(dxf_file), 1.0, line_width_mm, layer_id)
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


def is_traces_uuid(uuid_str: str) -> bool:
    """Check if a UUID belongs to a Traces import (generated with our namespace)."""
    try:
        # Check if UUID was generated using our namespace
        # UUIDs generated with uuid5 from our namespace will have a specific pattern
        # We can check by trying to recreate it or by checking the UUID version
        uuid_obj = uuid.UUID(uuid_str)
        # UUID v5 has version 5 (bits 12-15 = 0101)
        # But this doesn't guarantee it's ours. Better: check if it's in our namespace
        # Actually, simpler: check if we can find it by trying to match patterns
        # Or even simpler: store a list of known Traces UUIDs, or use a different approach
        
        # For now, we'll use a different approach: check copper layers and remove all graphics
        # Or better: use a comment/note field if available
        # Actually, the simplest: when removing Traces, remove all graphics on copper layers
        # that were imported (we track this by checking if they exist)
        return False  # We'll handle this differently
    except:
        return False


def remove_traces_graphics(pcb_file: Path, copper_layers: list[str]) -> bool:
    """Remove all graphics items on copper layers that were imported from Traces.dxf.
    
    This removes all graphics on the specified copper layers, assuming they are from Traces.dxf.
    """
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        return False
    
    # Remove graphics from all copper layers
    for layer_name in copper_layers:
        pcb_content = remove_layer_graphics(pcb_content, layer_name)
    
    # Write back
    try:
        pcb_file.write_text(pcb_content, encoding='utf-8')
        print(f"Removed Traces graphics from copper layers: {', '.join(copper_layers)}", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        return False


def extract_uuids_from_layer(pcb_content: str, layer_name: str) -> list[str]:
    """Extract UUIDs of graphics items on a specific layer from PCB content."""
    uuids = []
    i = 0
    
    while i < len(pcb_content):
        # Look for graphics item start
        if i < len(pcb_content) - 3 and pcb_content[i] == '(' and pcb_content[i+1:i+3] == 'gr':
            match = re.match(r'\(gr_\w+', pcb_content[i:])
            if match:
                end_pos = find_matching_paren(pcb_content, i)
                if end_pos == -1:
                    i += 1
                    continue
                
                graphics_block = pcb_content[i:end_pos + 1]
                
                # Check if it's on the specified layer
                layer_escaped = re.escape(layer_name)
                layer_patterns = [
                    rf'\(layer\s+"{layer_escaped}"\)',
                    rf"\(layer\s+'{layer_escaped}'\)",
                    rf'\(layer\s+{layer_escaped}\)',
                    rf'\(layer\s+"{layer_escaped}"',
                    rf"\(layer\s+'{layer_escaped}'",
                    rf'\(layer\s+{layer_escaped}',
                    rf'\(layer\s*"{layer_escaped}"\)',
                    rf'\(layer\s*"{layer_escaped}"',
                    rf'\(layer\s*{layer_escaped}\)',
                    rf'\(layer\s*{layer_escaped}',
                ]
                
                is_target_layer = any(re.search(pattern, graphics_block, re.DOTALL) for pattern in layer_patterns)
                
                if is_target_layer:
                    uuid_match = re.search(r'\(uuid\s+"([^"]+)"\)', graphics_block)
                    if uuid_match:
                        uuids.append(uuid_match.group(1))
                
                i = end_pos + 1
                continue
        
        i += 1
    
    return uuids


def process_dxf_import(pcb_file: Path, dxf_file: Path, layer_name: str, y_offset: float = 220.0, create_group: bool = True, line_width: float = 0.2, is_traces: bool = False) -> tuple[bool, list[str]]:
    """Process a single DXF import: remove old graphics and import new ones.
    
    Args:
        pcb_file: Path to PCB file
        dxf_file: Path to DXF file
        layer_name: Layer name to import to
        y_offset: Y-axis offset for coordinate transformation
        create_group: Whether to create a group for imported items
        line_width: Line width in mm (default 0.2mm)
        is_traces: If True, use special UUID generation for Traces identification
    
    Returns:
        tuple: (success: bool, uuids: list[str]) - List of UUIDs of imported items
    """
    print(f"Processing {dxf_file.name} for {layer_name} layer...", file=sys.stderr)
    
    # Step 1: Remove all existing graphics on this layer
    print(f"Removing existing {layer_name} graphics...", file=sys.stderr)
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        return False, []
    
    # Remove graphics on this layer
    cleaned_content = remove_layer_graphics(pcb_content, layer_name)
    
    # Write back the cleaned content
    try:
        pcb_file.write_text(cleaned_content, encoding='utf-8')
        print(f"Removed {layer_name} graphics from PCB file.", file=sys.stderr)
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        return False, []
    
    # Step 2: Import DXF file
    print(f"Importing {dxf_file} to {layer_name} layer with {line_width}mm line width...", file=sys.stderr)
    
    # Try using KiCad API first, fallback to direct DXF parsing
    if import_dxf_using_api(pcb_file, dxf_file, layer_name, line_width=line_width):
        print(f"Successfully imported {dxf_file.name} using KiCad API.", file=sys.stderr)
        # Extract UUIDs from the imported items
        try:
            pcb_content = pcb_file.read_text(encoding='utf-8')
            uuids = extract_uuids_from_layer(pcb_content, layer_name)
            return True, uuids
        except Exception as e:
            print(f"Warning: Could not extract UUIDs: {e}", file=sys.stderr)
            return True, []
    else:
        print("KiCad API not available, using direct DXF parsing...", file=sys.stderr)
        success, uuids = parse_dxf_and_add_graphics(pcb_file, dxf_file, layer_name, y_offset=y_offset, create_group=create_group, line_width=line_width, is_traces=is_traces)
        if success:
            print(f"Successfully imported {dxf_file.name}.", file=sys.stderr)
            return True, uuids
        else:
            print(f"Error: Failed to import {dxf_file.name}.", file=sys.stderr)
            return False, []


def create_master_group(pcb_file: Path, all_uuids: list[str]) -> bool:
    """Create a single master group containing all UUIDs."""
    if not all_uuids:
        return True
    
    try:
        pcb_content = pcb_file.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading PCB file: {e}", file=sys.stderr)
        return False
    
    # Format UUIDs for group members (wrap to multiple lines if many items)
    members_text = '\t\t(members'
    members_per_line = 8
    for idx, item_uuid in enumerate(all_uuids):
        if idx % members_per_line == 0:
            members_text += '\n\t\t\t'
        members_text += f' "{item_uuid}"'
    members_text += '\n\t\t)'
    
    group_uuid = str(uuid.uuid4())
    group_item = f'''\t(group ""
    \t\t(uuid "{group_uuid}")
    \t\t(locked yes)
{members_text}
    \t)'''
    
    # Find where to insert group (before the closing parenthesis of the main kicad_pcb structure)
    insert_pos = pcb_content.rfind('\n)')
    if insert_pos == -1:
        insert_pos = len(pcb_content) - 1
    
    # Insert group
    pcb_content = pcb_content[:insert_pos] + '\n' + group_item + '\n' + pcb_content[insert_pos:]
    
    # Write back
    try:
        pcb_file.write_text(pcb_content, encoding='utf-8')
        print(f"Created master group with {len(all_uuids)} items.", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error writing PCB file: {e}", file=sys.stderr)
        return False


def main():
    """Main function."""
    # Get current directory
    current_dir = Path.cwd()
    
    # Find PCB file
    pcb_file = find_pcb_file(current_dir)
    if not pcb_file:
        print(f"Error: .kicad_pcb file not found in {current_dir}", file=sys.stderr)
        sys.exit(1)
    
    print(f"Found PCB file: {pcb_file}", file=sys.stderr)
    
    # Configuration for DXF imports
    # Note: Layer names must match KiCad's internal layer names (not display names)
    # "Dwgs.User" is the internal name for "User.Drawings" layer
    dxf_configs = [
        {
            "filename": "Edge.Cuts.dxf",
            "layer_name": "Edge.Cuts",
            "y_offset": 220.0,
        },
        {
            "filename": "User.Drawings.dxf",
            "layer_name": "Dwgs.User",
            "y_offset": 220.0,
        },
    ]
    
    # Process Edge.Cuts and User.Drawings (create individual groups for each)
    for config in dxf_configs:
        dxf_file = find_dxf_file(current_dir, config["filename"])
        if not dxf_file:
            print(f"Warning: {config['filename']} not found, skipping...", file=sys.stderr)
            continue
        
        print(f"Found DXF file: {dxf_file}", file=sys.stderr)
        
        success, uuids = process_dxf_import(
            pcb_file,
            dxf_file,
            config["layer_name"],
            y_offset=config["y_offset"],
            create_group=True  # Create individual groups for Edge.Cuts and User.Drawings
        )
        
        if not success:
            print(f"Error: Failed to process {config['filename']}", file=sys.stderr)
            sys.exit(1)
    
    # Collect Traces UUIDs separately for master group
    traces_uuids = []
    
    # Check if Traces.dxf exists and import it to all 4 copper layers
    traces_file = find_dxf_file(current_dir, "Traces.dxf")
    if traces_file:
        print(f"Found Traces.dxf file: {traces_file}", file=sys.stderr)
        
        # Copper layer names
        copper_layers = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
        
        # Remove existing Traces graphics from copper layers first
        print("Removing existing Traces graphics from copper layers...", file=sys.stderr)
        if not remove_traces_graphics(pcb_file, copper_layers):
            print("Warning: Failed to remove existing Traces graphics.", file=sys.stderr)
        
        # Import Traces.dxf to all 4 copper layers with 0.3mm line width
        for layer_name in copper_layers:
            print(f"Importing Traces.dxf to {layer_name} layer with 0.3mm line width...", file=sys.stderr)
            
            success, uuids = process_dxf_import(
                pcb_file,
                traces_file,
                layer_name,
                y_offset=220.0,
                create_group=False,  # Don't create individual groups - will create master group later
                line_width=0.3,  # Use 0.3mm for Traces
                is_traces=True  # Mark as Traces import for UUID identification
            )
            
            if not success:
                print(f"Error: Failed to import Traces.dxf to {layer_name}", file=sys.stderr)
                sys.exit(1)
            
            traces_uuids.extend(uuids)
        
        # Create a single master group containing all Traces imports
        if traces_uuids:
            if not create_master_group(pcb_file, traces_uuids):
                print("Warning: Failed to create master group for Traces.", file=sys.stderr)
    else:
        print("Traces.dxf not found, skipping copper layer imports.", file=sys.stderr)
    
    print("All DXF imports completed successfully.", file=sys.stderr)
    sys.exit(0)


if __name__ == '__main__':
    main()
