#!/usr/bin/env python3
"""
Copy a KiCad schematic sheet between projects, updating all references.
"""

import sys
import re
import uuid
import json
import argparse
from pathlib import Path
from typing import Optional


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


def extract_project_uuid(schematic_file: Path) -> Optional[str]:
    """Extract root UUID from schematic file."""
    try:
        content = schematic_file.read_text(encoding='utf-8')
        # Try with quotes first, then without quotes
        match = re.search(r'\(uuid\s+"([^"]+)"\)', content)
        if match:
            return match.group(1)
        # Try without quotes (some KiCad versions don't use quotes)
        match = re.search(r'\(uuid\s+([a-f0-9-]+)\)', content, re.IGNORECASE)
        if match:
            return match.group(1)
        return None
    except Exception:
        return None


def clean_instances_section(content: str, new_project_uuid: str, new_sheet_uuid: str,
                           new_project_name: str) -> str:
    """Remove old project paths and update remaining paths to new project."""
    instances_pattern = r'\(instances\s+((?:\(project[^)]+\)\s*)+)\)'
    
    def clean_instances(match):
        instances_content = match.group(1)
        cleaned_entries = []
        i = 0
        
        while i < len(instances_content):
            if instances_content[i:i+8] == '(project':
                end = find_matching_paren(instances_content, i)
                if end == -1:
                    break
                
                entry = instances_content[i:end+1]
                path_match = re.search(r'\(path\s+"([^"]+)"', entry)
                
                if path_match:
                    path_parts = [p for p in path_match.group(1).strip('/').split('/') if p]
                    
                    if path_parts and path_parts[0] == new_project_uuid:
                        if len(path_parts) == 1:
                            new_path = f"/{new_project_uuid}/{new_sheet_uuid}"
                        else:
                            new_path = f"/{new_project_uuid}/{new_sheet_uuid}"
                            if len(path_parts) > 2:
                                new_path += "/" + "/".join(path_parts[2:])
                        
                        entry = re.sub(r'\(path\s+"[^"]+"', f'(path "{new_path}"', entry)
                        entry = re.sub(rf'\(project\s+"[^"]+"', rf'(project "{new_project_name}"', entry)
                        cleaned_entries.append(entry)
                
                i = end + 1
            else:
                i += 1
        
        return f'(instances {" ".join(cleaned_entries)})' if cleaned_entries else ''
    
    return re.sub(instances_pattern, clean_instances, content, flags=re.DOTALL)


def copy_and_fix_schematic(source: Path, target: Path, new_project_name: str,
                          new_project_uuid: Optional[str] = None,
                          new_sheet_uuid: Optional[str] = None,
                          main_schematic: Optional[Path] = None,
                          dry_run: bool = False) -> bool:
    """Copy schematic file and fix all project references."""
    if not source.exists():
        print(f"Error: Source file {source} does not exist", file=sys.stderr)
        return False
    
    try:
        content = source.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading {source}: {e}", file=sys.stderr)
        return False
    
    if new_sheet_uuid is None:
        new_sheet_uuid = str(uuid.uuid4())
        print(f"Generated new sheet UUID: {new_sheet_uuid}", file=sys.stderr)
    
    project_dir = target.parent.parent if target.parent.name in ('sheets', 'sheet') else target.parent
    
    if new_project_uuid is None:
        if main_schematic and main_schematic.exists():
            new_project_uuid = extract_project_uuid(main_schematic)
            if new_project_uuid:
                print(f"Detected project UUID from {main_schematic}: {new_project_uuid}", file=sys.stderr)
        
        if not new_project_uuid:
            if not main_schematic or not main_schematic.exists():
                main_sch = find_main_schematic(project_dir, new_project_name)
                if not main_sch:
                    main_sch = project_dir / f"{new_project_name}.kicad_sch"
            else:
                main_sch = main_schematic
            
            if main_sch and main_sch.exists():
                new_project_uuid = extract_project_uuid(main_sch)
                if new_project_uuid:
                    print(f"Auto-detected project UUID from {main_sch}: {new_project_uuid}", file=sys.stderr)
        
        if not new_project_uuid:
            print("Error: Could not determine project UUID.", file=sys.stderr)
            return False
    
    content = re.sub(r'^\(uuid\s+"[^"]+"\)', f'(uuid "{new_sheet_uuid}")', content, flags=re.MULTILINE)
    content = clean_instances_section(content, new_project_uuid, new_sheet_uuid, new_project_name)
    content = re.sub(rf'\(project\s+"[^"]+"', rf'(project "{new_project_name}"', content)
    
    if dry_run:
        print(f"Would copy {source} -> {target}", file=sys.stderr)
        print(f"  New sheet UUID: {new_sheet_uuid}", file=sys.stderr)
        print(f"  Project UUID: {new_project_uuid}", file=sys.stderr)
        print(f"  Project name: {new_project_name}", file=sys.stderr)
        return True
    
    target.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        target.write_text(content, encoding='utf-8')
        print(f"Copied and fixed: {source} -> {target}", file=sys.stderr)
        print(f"  New sheet UUID: {new_sheet_uuid}", file=sys.stderr)
        
        if not dry_run:
            project_dir = target.parent.parent if target.parent.name in ('sheets', 'sheet') else target.parent
            main_sch = find_main_schematic(project_dir, new_project_name)
            if main_sch and main_sch.exists():
                sheet_name = target.stem
                sheet_file_path = str(target.relative_to(project_dir))
                add_sheet_to_main_schematic(main_sch, new_sheet_uuid, sheet_name, sheet_file_path, new_project_uuid, dry_run)
            
            project_file = find_project_file(project_dir)
            if project_file:
                sheet_name = target.stem
                add_sheet_to_project_file(project_file, new_sheet_uuid, sheet_name, dry_run)
        
        return True
    except Exception as e:
        print(f"Error writing {target}: {e}", file=sys.stderr)
        return False


def find_project_file(start_dir: Path) -> Optional[Path]:
    """Find .kicad_pro file recursively from start directory."""
    projects = sorted(start_dir.rglob("*.kicad_pro"))
    return projects[0] if projects else None


def resolve_source_path(source_str: str) -> Optional[Path]:
    """Resolve source path with auto-completion and tilde expansion."""
    if source_str.startswith('~'):
        source_str = str(Path(source_str).expanduser())
    
    source_path = Path(source_str)
    
    if source_path.exists():
        return source_path.resolve()
    
    if not source_path.suffix:
        candidate = source_path.with_suffix('.kicad_sch')
        if candidate.exists():
            return candidate.resolve()
    
    if not source_path.is_absolute():
        resolved = Path.cwd() / source_path
        if resolved.exists():
            return resolved.resolve()
        if not resolved.suffix:
            candidate = resolved.with_suffix('.kicad_sch')
            if candidate.exists():
                return candidate.resolve()
    
    return None


def resolve_target_path(target_str: str) -> Path:
    """Resolve target path with auto-completion."""
    if target_str.startswith('~'):
        target_str = str(Path(target_str).expanduser())
    
    target_path = Path(target_str)
    
    if target_path.suffix == '.kicad_sch':
        return target_path
    
    if not target_path.suffix:
        return target_path.with_suffix('.kicad_sch')
    
    return target_path


def get_project_dir(target_path: Path) -> Path:
    """Determine project directory from target path."""
    if target_path.parent.name in ('sheets', 'sheet'):
        return target_path.parent.parent
    return target_path.parent


def find_main_schematic(project_dir: Path, project_name: str) -> Optional[Path]:
    """Find main schematic file in project directory."""
    main_sch = project_dir / f"{project_name}.kicad_sch"
    if main_sch.exists():
        return main_sch
    
    for sch_file in project_dir.glob("*.kicad_sch"):
        if sch_file.name != project_name + ".kicad_sch":
            continue
        return sch_file
    
    return None


def find_existing_sheet_positions(content: str) -> list:
    """Extract all existing sheet positions from schematic content."""
    positions = []
    sheet_pattern = r'\(sheet[^)]*\(at\s+([\d.]+)\s+([\d.]+)'
    
    for match in re.finditer(sheet_pattern, content):
        x = float(match.group(1))
        y = float(match.group(2))
        positions.append((x, y))
    
    return positions


def calculate_new_sheet_position(existing_positions: list, sheet_width: float = 34.45, 
                                 sheet_height: float = 22.86, spacing: float = 10.0) -> tuple:
    """Calculate a new sheet position that doesn't overlap with existing sheets."""
    if not existing_positions:
        return (49.53, 63.5)
    
    max_x = max(pos[0] for pos in existing_positions)
    max_y = max(pos[1] for pos in existing_positions)
    
    new_x = max_x + sheet_width + spacing
    new_y = max_y
    
    return (new_x, new_y)


def add_sheet_to_main_schematic(main_sch: Path, sheet_uuid: str, sheet_name: str,
                                 sheet_file_path: str, project_uuid: str, dry_run: bool) -> bool:
    """Add sheet reference to main schematic file."""
    try:
        content = main_sch.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error reading {main_sch}: {e}", file=sys.stderr)
        return False
    
    if f'"Sheetfile" "{sheet_file_path}"' in content:
        print(f"Sheet already exists in {main_sch}", file=sys.stderr)
        return True
    
    existing_positions = find_existing_sheet_positions(content)
    sheet_x, sheet_y = calculate_new_sheet_position(existing_positions)
    
    sheet_width = 34.45
    sheet_height = 22.86
    sheetname_y = sheet_y - 0.7116
    sheetfile_y = sheet_y + sheet_height + 2.0
    
    sheet_entry = f'''\t(sheet
		(at {sheet_x:.2f} {sheet_y:.2f})
		(size {sheet_width:.2f} {sheet_height:.2f})
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(dnp no)
		(fields_autoplaced yes)
		(stroke
			(width 0.1524)
			(type solid)
		)
		(fill
			(color 0 0 0 0.0000)
		)
		(uuid "{sheet_uuid}")
		(property "Sheetname" "{sheet_name}"
			(at {sheet_x:.2f} {sheetname_y:.4f} 0)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left bottom)
			)
		)
		(property "Sheetfile" "{sheet_file_path}"
			(at {sheet_x:.2f} {sheetfile_y:.4f} 0)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left top)
			)
		)
		(instances
			(project "{Path(main_sch).stem}"
				(path "/{project_uuid}"
					(page "2")
				)
			)
		)
	)'''
    
    if dry_run:
        print(f"Would add sheet entry to {main_sch}", file=sys.stderr)
        return True
    
    sheet_instances_pos = content.find('(sheet_instances')
    if sheet_instances_pos > 0:
        last_sheet_end = content.rfind('\n\t)', 0, sheet_instances_pos)
        if last_sheet_end > 0:
            insert_pos = last_sheet_end + len('\n\t)')
            content = content[:insert_pos] + '\n\t' + sheet_entry + content[insert_pos:]
        else:
            lib_symbols_pos = content.find('(lib_symbols)')
            if lib_symbols_pos > 0:
                lib_symbols_end = content.find('\n', lib_symbols_pos)
                content = content[:lib_symbols_end+1] + '\t' + sheet_entry + '\n' + content[lib_symbols_end+1:]
    else:
        lib_symbols_pos = content.find('(lib_symbols)')
        if lib_symbols_pos > 0:
            lib_symbols_end = content.find('\n', lib_symbols_pos)
            content = content[:lib_symbols_end+1] + '\t' + sheet_entry + '\n' + content[lib_symbols_end+1:]
    
    try:
        main_sch.write_text(content, encoding='utf-8')
        print(f"Added sheet entry to {main_sch}", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error writing {main_sch}: {e}", file=sys.stderr)
        return False


def add_sheet_to_project_file(project_file: Path, sheet_uuid: str, sheet_name: str, dry_run: bool) -> bool:
    """Add sheet entry to kicad_pro file."""
    try:
        with open(project_file, 'r') as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error reading {project_file}: {e}", file=sys.stderr)
        return False
    
    if "sheets" not in data:
        data["sheets"] = []
    
    for sheet_entry in data["sheets"]:
        if len(sheet_entry) >= 2 and sheet_entry[0] == sheet_uuid:
            print(f"Sheet already exists in {project_file}", file=sys.stderr)
            return True
    
    data["sheets"].append([sheet_uuid, sheet_name])
    
    if dry_run:
        print(f"Would add sheet entry to {project_file}", file=sys.stderr)
        return True
    
    try:
        with open(project_file, 'w') as f:
            json.dump(data, f, indent=2)
        print(f"Added sheet entry to {project_file}", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error writing {project_file}: {e}", file=sys.stderr)
        return False


def main():
    parser = argparse.ArgumentParser(
        description='Copy a KiCad schematic sheet between projects with proper reference updates.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  ./copy-kicad_sch.py ../old-project/sheets/mcu.kicad_sch sheets/mcu.kicad_sch
  ./copy-kicad_sch.py ../old-project/sheets/mcu.kicad_sch sheets/mcu.kicad_sch --dry-run
        """
    )
    
    parser.add_argument('source_pos', type=str, nargs='?', metavar='SOURCE',
                       help='Source schematic file path (positional)')
    parser.add_argument('target_pos', type=str, nargs='?', metavar='TARGET',
                       help='Target schematic file path (positional)')
    parser.add_argument('--source', '-s', type=str, dest='source_flag',
                       help='Source schematic file path (alternative to positional)')
    parser.add_argument('--target', '-t', type=str, dest='target_flag',
                       help='Target schematic file path (alternative to positional)')
    parser.add_argument('--new-project', '-n', type=str,
                       help='New project name (auto-detected from .kicad_pro if not provided)')
    parser.add_argument('--project-uuid', '-u', type=str,
                       help='New project root UUID (auto-detected if not provided)')
    parser.add_argument('--sheet-uuid', type=str,
                       help='New sheet UUID (auto-generated if not provided)')
    parser.add_argument('--main-schematic', '-m', type=Path,
                       help='Path to main schematic file (for UUID detection)')
    parser.add_argument('--dry-run', action='store_true',
                       help='Show what would be done without making changes')
    
    args = parser.parse_args()
    
    source_str = args.source_flag or args.source_pos
    target_str = args.target_flag or args.target_pos
    
    if not source_str:
        parser.error("Source file required (use positional argument or --source)")
    if not target_str:
        parser.error("Target file required (use positional argument or --target)")
    
    source_path = resolve_source_path(source_str)
    if not source_path or not source_path.exists():
        print(f"Error: Source file not found: {source_str}", file=sys.stderr)
        if not source_str.endswith('.kicad_sch'):
            print(f"  Tried: {source_str}.kicad_sch", file=sys.stderr)
        sys.exit(1)
    
    target_path = resolve_target_path(target_str)
    project_dir = get_project_dir(target_path)
    project_file = find_project_file(project_dir)
    
    project_name = args.new_project
    if not project_name:
        if project_file:
            project_name = project_file.stem
            print(f"Auto-detected project name from {project_file.name}: {project_name}", file=sys.stderr)
        else:
            main_sch = project_dir / f"{project_dir.name}.kicad_sch"
            if main_sch.exists():
                project_name = main_sch.stem
                print(f"Auto-detected project name from schematic: {project_name}", file=sys.stderr)
            else:
                print("Error: Could not determine project name.", file=sys.stderr)
                print(f"  Searched for .kicad_pro in: {project_dir}", file=sys.stderr)
                print(f"  Searched for schematic: {main_sch}", file=sys.stderr)
                print("  Use --new-project to specify manually", file=sys.stderr)
                sys.exit(1)
    
    main_sch = args.main_schematic
    if not main_sch:
        main_sch = find_main_schematic(project_dir, project_name)
        if not main_sch:
            if project_file:
                main_sch = project_file.parent / f"{project_name}.kicad_sch"
            else:
                main_sch = project_dir / f"{project_name}.kicad_sch"
    
    if copy_and_fix_schematic(source_path, target_path, project_name,
                              args.project_uuid, args.sheet_uuid, main_sch, args.dry_run):
        if args.dry_run:
            print("\nDry run complete. Use without --dry-run to apply changes.")
        else:
            print("\nCopy complete!")
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == '__main__':
    main()
