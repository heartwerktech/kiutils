#!/usr/bin/env python3
"""
Consolidated script to copy symbols, footprints, and 3D models from source KiCad libraries
to a destination library. Handles merging while avoiding duplicates and preserves linking.
"""

import sys
import re
import os
import shutil
import argparse
from pathlib import Path
from typing import List, Tuple, Optional


def find_matching_paren(text: str, start_pos: int) -> int:
    """Find the matching closing parenthesis for an opening paren at start_pos."""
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


def parse_symbol_library(file_path: str) -> List[Tuple[str, str]]:
    """Parse a KiCad symbol library file and extract symbols."""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except (IOError, OSError) as e:
        print(f"Error reading symbol library {file_path}: {e}")
        return []
    
    symbols = []
    i = 0
    
    while i < len(content):
        if content[i:i+7] == '(symbol':
            start_pos = i
            end_pos = find_matching_paren(content, start_pos)
            
            if end_pos > 0:
                symbol_text = content[start_pos:end_pos+1]
                symbol_match = re.search(r'\(symbol\s+"([^"]+)"', symbol_text)
                if symbol_match:
                    symbol_name = symbol_match.group(1)
                    symbols.append((symbol_name, symbol_text))
                i = end_pos + 1
            else:
                i += 1
        else:
            i += 1
    
    return symbols


def extract_footprint_references(symbol_text: str) -> List[str]:
    """Extract footprint references from a symbol definition."""
    footprints = []
    # Look for (property "Footprint" "...")
    matches = re.findall(r'\(property\s+"Footprint"\s+"([^"]+)"', symbol_text)
    for match in matches:
        if match and match.strip():
            # Format can be "library:footprint_name" or just "footprint_name"
            footprint_ref = match.strip()
            if ':' in footprint_ref:
                # Extract just the footprint name after the colon
                footprint_ref = footprint_ref.split(':', 1)[1]
            footprints.append(footprint_ref)
    return footprints


def update_symbol_footprint_library(symbol_text: str, src_lib_name: str, dst_lib_name: str) -> str:
    """Update footprint library references in symbol text.
    
    Args:
        symbol_text: The symbol definition text
        src_lib_name: Source library name 
        dst_lib_name: Destination library name (e.g., "hw-parts")
    
    Returns:
        Updated symbol text with footprint library references replaced
    """
    # Pattern to match (property "Footprint" "library:footprint_name")
    pattern = r'(\(property\s+"Footprint"\s+")([^"]+)(")'
    
    def replace_footprint(match):
        prefix = match.group(1)
        footprint_ref = match.group(2)
        suffix = match.group(3)
        
        # Check if footprint reference contains library name
        if ':' in footprint_ref:
            lib_name, footprint_name = footprint_ref.split(':', 1)
            # Replace source library name with destination library name
            if lib_name == src_lib_name:
                return f'{prefix}{dst_lib_name}:{footprint_name}{suffix}'
        
        return match.group(0)  # Return unchanged if no match
    
    updated_text = re.sub(pattern, replace_footprint, symbol_text)
    return updated_text


def extract_library_name(file_path: str) -> str:
    """Extract library name from a symbol library file path.
    
    For example: /path/to/oldlib.kicad_sym -> hw-parts
    """
    basename = os.path.basename(file_path)
    if basename.endswith('.kicad_sym'):
        return basename[:-10]  # Remove .kicad_sym extension
    return basename


def extract_library_header(file_path: str) -> str:
    """Extract the header from a KiCad symbol library."""
    if not os.path.exists(file_path):
        return 'kicad_symbol_lib\n\t(version 20241209)\n\t(generator "kicad_symbol_editor")\n\t(generator_version "9.0")'
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except (IOError, OSError):
        return 'kicad_symbol_lib\n\t(version 20241209)\n\t(generator "kicad_symbol_editor")\n\t(generator_version "9.0")'
    
    symbol_pos = content.find('(symbol')
    if symbol_pos > 0:
        header_part = content[:symbol_pos].strip()
        if header_part.startswith('('):
            header_part = header_part[1:].strip()
        if header_part.startswith('kicad_symbol_lib'):
            return header_part
    
    return 'kicad_symbol_lib\n\t(version 20241209)\n\t(generator "kicad_symbol_editor")\n\t(generator_version "9.0")'


def merge_symbols(src_path: str, dst_path: str, overwrite: bool = False, symbol_filter: Optional[List[str]] = None, src_lib_name: Optional[str] = None, dst_lib_name: Optional[str] = None) -> Tuple[bool, List[Tuple[str, str]]]:
    """Merge symbols from source library into destination library.
    
    Args:
        src_path: Path to source symbol library file
        dst_path: Path to destination symbol library file
        overwrite: Whether to overwrite existing symbols
        symbol_filter: Optional list of symbol names to copy
        src_lib_name: Optional source library name for footprint reference updates
        dst_lib_name: Optional destination library name for footprint reference updates
    
    Returns:
        Tuple of (success, list of (symbol_name, symbol_text) tuples for copied symbols)
    """
    print(f"\n=== Copying Symbols ===")
    print(f"Reading source library: {src_path}")
    
    if not os.path.exists(src_path):
        print(f"Error: Source symbol file not found: {src_path}")
        return False, []
    
    src_symbols = parse_symbol_library(src_path)
    if not src_symbols:
        print("Error: Could not parse source symbol library or library is empty")
        return False, []
    
    # Filter symbols if filter is provided
    if symbol_filter:
        symbol_filter_set = set(symbol_filter)
        src_symbols = [(name, text) for name, text in src_symbols if name in symbol_filter_set]
        if not src_symbols:
            print(f"Error: None of the specified symbols found in source library")
            return False, []
        print(f"Filtering to {len(src_symbols)} specified symbol(s)")
    else:
        print(f"Found {len(src_symbols)} symbols in source library")
    
    existing_symbols = []
    existing_names = set()
    if os.path.exists(dst_path):
        existing_symbols = parse_symbol_library(dst_path)
        existing_names = {name for name, _ in existing_symbols}
        print(f"Found {len(existing_names)} existing symbols in destination library")
    
    header = extract_library_header(dst_path)
    symbols_dict = {name: text for name, text in existing_symbols}
    skipped = []
    copied_symbols = []
    
    # Update footprint library references if library names provided
    for name, text in src_symbols:
        # Update footprint library references
        if src_lib_name and dst_lib_name:
            text = update_symbol_footprint_library(text, src_lib_name, dst_lib_name)
        
        if name in existing_names:
            if overwrite:
                print(f"  Overwriting existing symbol: {name}")
                symbols_dict[name] = text
                copied_symbols.append((name, text))
            else:
                print(f"  Skipping existing symbol: {name} (use --overwrite to replace)")
                skipped.append(name)
        else:
            print(f"  Adding new symbol: {name}")
            symbols_dict[name] = text
            copied_symbols.append((name, text))
    
    if len(symbols_dict) == len(existing_names) and not overwrite:
        print("No new symbols to add.")
        return False, []
    
    print(f"\nWriting {len(symbols_dict)} symbols to destination library...")
    
    dst_dir = os.path.dirname(dst_path)
    if dst_dir:
        os.makedirs(dst_dir, exist_ok=True)
    
    try:
        with open(dst_path, 'w', encoding='utf-8') as f:
            f.write(f"({header}\n")
            for name in sorted(symbols_dict.keys()):
                text = symbols_dict[name]
                indented = '\n'.join('\t' + line if line.strip() else line 
                                    for line in text.split('\n'))
                f.write(f"{indented}\n")
            f.write(")\n")
    except (IOError, OSError) as e:
        print(f"Error writing symbol library: {e}")
        return False, []
    
    print(f"Successfully merged symbols into: {dst_path}")
    if skipped:
        print(f"Skipped {len(skipped)} existing symbols: {', '.join(skipped)}")
    
    return True, copied_symbols


def get_footprint_files(pretty_dir: str) -> List[str]:
    """Get all .kicad_mod files from a .pretty directory."""
    if not os.path.isdir(pretty_dir):
        return []
    
    try:
        return sorted(f for f in os.listdir(pretty_dir) if f.endswith('.kicad_mod'))
    except (IOError, OSError):
        return []


def resolve_env_vars(path: str) -> str:
    """Resolve environment variables in a path string."""
    # Handle ${VAR} and ${VAR}/subpath patterns
    def replace_var(match):
        var_name = match.group(1)
        env_value = os.environ.get(var_name, '')
        if env_value:
            return env_value
        return match.group(0)  # Return original if not found
    
    # Replace ${VAR} patterns
    resolved = re.sub(r'\$\{([^}]+)\}', replace_var, path)
    return resolved


def extract_3d_model_paths(footprint_path: str) -> List[Tuple[str, str]]:
    """Extract 3D model file paths from a footprint file.
    
    Returns:
        List of tuples: (original_path, resolved_path)
    """
    try:
        with open(footprint_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except (IOError, OSError):
        return []
    
    matches = re.findall(r'\(model\s+"([^"]+)"', content)
    model_paths = []
    
    for match in matches:
        original_path = match
        # Skip KiCad system directories
        if '${KICAD6_3DMODEL_DIR}' in match or '${KICAD8_3DMODEL_DIR}' in match:
            continue
        
        # Resolve environment variables
        resolved_path = resolve_env_vars(original_path)
        
        # Remove ${KIPRJMOD} prefix if present
        if '${KIPRJMOD}' in original_path:
            resolved_path = resolved_path.replace('${KIPRJMOD}/', '')
            # Also try resolving KIPRJMOD if it's set
            if 'KIPRJMOD' in os.environ:
                resolved_path = resolved_path.replace(os.environ['KIPRJMOD'] + '/', '')
        
        model_paths.append((original_path, resolved_path))
    
    return model_paths


def copy_footprints(src_pretty: str, dst_pretty: str, overwrite: bool = False, footprint_filter: Optional[List[str]] = None) -> Tuple[bool, List[Tuple[str, str]], List[str]]:
    """Copy footprints from source .pretty directory to destination.
    
    Args:
        footprint_filter: Optional list of footprint names (without .kicad_mod extension) to copy
    
    Returns:
        Tuple of (success, list of (original_path, resolved_path) tuples, list of footprint files)
    """
    print(f"\n=== Copying Footprints ===")
    print(f"Reading source footprint library: {src_pretty}")
    
    if not os.path.isdir(src_pretty):
        print(f"Error: Source footprint directory not found: {src_pretty}")
        return False, [], []
    
    src_footprints = get_footprint_files(src_pretty)
    
    # Filter footprints if filter is provided
    if footprint_filter:
        footprint_filter_set = {fp + '.kicad_mod' if not fp.endswith('.kicad_mod') else fp for fp in footprint_filter}
        src_footprints = [fp for fp in src_footprints if fp in footprint_filter_set]
        if not src_footprints:
            print(f"Error: None of the specified footprints found in source library")
            return False, [], []
        print(f"Filtering to {len(src_footprints)} specified footprint(s)")
    else:
        print(f"Found {len(src_footprints)} footprints in source library")
    
    os.makedirs(dst_pretty, exist_ok=True)
    
    existing = set()
    if os.path.isdir(dst_pretty):
        existing = set(get_footprint_files(dst_pretty))
        print(f"Found {len(existing)} existing footprints in destination library")
    
    copied = []
    skipped = []
    errors = []
    all_3d_paths = []
    copied_footprint_files = []
    
    for fp_file in src_footprints:
        src_path = os.path.join(src_pretty, fp_file)
        dst_path = os.path.join(dst_pretty, fp_file)
        
        model_paths = extract_3d_model_paths(src_path)
        all_3d_paths.extend(model_paths)
        
        if fp_file in existing:
            if overwrite:
                print(f"  Overwriting existing footprint: {fp_file}")
                try:
                    shutil.copy2(src_path, dst_path)
                    copied.append(fp_file)
                    copied_footprint_files.append(dst_path)
                except Exception as e:
                    print(f"    Error copying {fp_file}: {e}")
                    errors.append(fp_file)
            else:
                print(f"  Skipping existing footprint: {fp_file} (use --overwrite to replace)")
                skipped.append(fp_file)
        else:
            print(f"  Adding new footprint: {fp_file}")
            try:
                shutil.copy2(src_path, dst_path)
                copied.append(fp_file)
                copied_footprint_files.append(dst_path)
            except Exception as e:
                print(f"    Error copying {fp_file}: {e}")
                errors.append(fp_file)
    
    print(f"\nSummary:")
    print(f"  Copied: {len(copied)} footprints")
    if skipped:
        print(f"  Skipped: {len(skipped)} existing footprints: {', '.join(skipped)}")
    if errors:
        print(f"  Errors: {len(errors)} footprints failed to copy: {', '.join(errors)}")
    
    if copied:
        print(f"Successfully copied footprints to: {dst_pretty}")
        return True, all_3d_paths, copied_footprint_files
    elif not skipped and not errors:
        print("No footprints found to copy.")
        return False, [], []
    else:
        return len(errors) == 0, all_3d_paths, copied_footprint_files


def find_related_footprints(symbols: List[Tuple[str, str]], pretty_dir: str) -> List[str]:
    """Find footprints related to the given symbols.
    
    Looks for footprints by:
    1. Footprint references in symbol properties
    2. Footprint names matching symbol names
    
    Returns:
        List of footprint filenames (with .kicad_mod extension)
    """
    if not os.path.isdir(pretty_dir):
        return []
    
    available_footprints = set(get_footprint_files(pretty_dir))
    related_footprints = set()
    
    for symbol_name, symbol_text in symbols:
        # Extract footprint references from symbol
        footprint_refs = extract_footprint_references(symbol_text)
        for ref in footprint_refs:
            # Try exact match
            fp_name = ref + '.kicad_mod'
            if fp_name in available_footprints:
                related_footprints.add(fp_name)
            else:
                # Try partial match (footprint name might have prefix/suffix)
                for fp in available_footprints:
                    fp_base = fp.replace('.kicad_mod', '')
                    if ref in fp_base or fp_base in ref:
                        related_footprints.add(fp)
        
        # Also try matching by symbol name
        symbol_fp_name = symbol_name + '.kicad_mod'
        if symbol_fp_name in available_footprints:
            related_footprints.add(symbol_fp_name)
        else:
            # Try partial match
            for fp in available_footprints:
                fp_base = fp.replace('.kicad_mod', '')
                if symbol_name in fp_base or fp_base in symbol_name:
                    related_footprints.add(fp)
    
    return sorted(list(related_footprints))


def find_3d_model_dirs(src_path: str) -> List[str]:
    """Find 3D model directories in source directory or near source file."""
    model_dirs = []
    
    if os.path.isfile(src_path):
        search_dir = os.path.dirname(src_path)
        base_name = os.path.splitext(os.path.basename(src_path))[0]
    else:
        search_dir = src_path
        base_name = None
        if os.path.isdir(search_dir):
            try:
                for item in os.listdir(search_dir):
                    if item.endswith('.kicad_sym'):
                        base_name = os.path.splitext(item)[0]
                        break
            except (IOError, OSError):
                pass
    
    if not os.path.exists(search_dir):
        return []
    
    if base_name:
        dir_3d = os.path.join(search_dir, f"{base_name}.3d")
        if os.path.isdir(dir_3d):
            model_dirs.append(dir_3d)
    
    dir_3D = os.path.join(search_dir, '3D')
    if os.path.isdir(dir_3D):
        model_dirs.append(dir_3D)
    
    parent_dir = os.path.dirname(search_dir)
    if parent_dir != search_dir:
        parent_3D = os.path.join(parent_dir, '3D')
        if os.path.isdir(parent_3D):
            model_dirs.append(parent_3D)
    
    if os.path.isdir(search_dir):
        try:
            for item in os.listdir(search_dir):
                item_path = os.path.join(search_dir, item)
                if os.path.isdir(item_path):
                    item_3d = os.path.join(item_path, '3D')
                    if os.path.isdir(item_3d):
                        model_dirs.append(item_3d)
        except (IOError, OSError):
            pass
    
    return list(set(model_dirs))


def find_model_file(resolved_path: str, src_dirs: List[str]) -> Optional[str]:
    """Find a 3D model file in source directories using resolved path."""
    model_file = os.path.basename(resolved_path)
    model_dir = os.path.dirname(resolved_path) if os.path.dirname(resolved_path) else ''
    
    # First try the resolved path directly
    if os.path.isfile(resolved_path):
        return resolved_path
    
    # Try in source directories
    for src_dir in src_dirs:
        # Try full path
        test_path = os.path.join(src_dir, resolved_path)
        if os.path.isfile(test_path):
            return test_path
        
        # Try with directory structure
        if model_dir:
            test_path = os.path.join(src_dir, model_dir, model_file)
            if os.path.isfile(test_path):
                return test_path
        
        # Try just filename
        test_path = os.path.join(src_dir, model_file)
        if os.path.isfile(test_path):
            return test_path
        
        # Search recursively
        try:
            for root, dirs, files in os.walk(src_dir):
                if model_file in files:
                    return os.path.join(root, model_file)
                # Try matching directory name
                dir_basename = os.path.basename(model_dir) if model_dir else ''
                if dir_basename and dir_basename in dirs:
                    test_path = os.path.join(root, dir_basename, model_file)
                    if os.path.isfile(test_path):
                        return test_path
        except (IOError, OSError):
            continue
    
    return None


def update_footprint_3d_references(footprint_path: str, path_mapping: dict) -> bool:
    """Update 3D model references in a footprint file.
    
    Args:
        footprint_path: Path to footprint file
        path_mapping: Dictionary mapping original paths to new relative paths
    
    Returns:
        True if file was updated, False otherwise
    """
    try:
        with open(footprint_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except (IOError, OSError):
        return False
    
    original_content = content
    
    # Replace each path mapping
    for old_path, new_path in path_mapping.items():
        # Escape special regex characters in the path
        escaped_old = re.escape(old_path)
        # Replace in model references
        pattern = r'\(model\s+"' + escaped_old + r'"'
        replacement = r'(model "' + new_path + r'"'
        content = re.sub(pattern, replacement, content)
    
    if content != original_content:
        try:
            with open(footprint_path, 'w', encoding='utf-8') as f:
                f.write(content)
            return True
        except (IOError, OSError):
            return False
    
    return False


def copy_3d_models(src_dirs: List[str], dst_3d: str, model_paths: List[Tuple[str, str]], overwrite: bool = False, footprint_files: Optional[List[str]] = None, relative_3d_path: Optional[str] = None) -> Tuple[bool, dict]:
    """Copy 3D model files to destination 3D directory.
    
    Args:
        src_dirs: List of source directories to search for 3D models
        dst_3d: Destination 3D directory (absolute path)
        model_paths: List of (original_path, resolved_path) tuples
        overwrite: Whether to overwrite existing files
        footprint_files: Optional list of footprint file paths to update with new references
        relative_3d_path: Relative path from project root to 3D directory (e.g., "lib/hw-parts/hw-parts.3d")
    
    Returns:
        Tuple of (success, path_mapping dict mapping original paths to new relative paths with ${KIPRJMOD})
    """
    print(f"\n=== Copying 3D Models ===")
    
    if not model_paths:
        print("No 3D model references found in footprints.")
        return True, {}
    
    # Deduplicate by resolved path
    unique_models = {}
    for original_path, resolved_path in model_paths:
        if resolved_path not in unique_models:
            unique_models[resolved_path] = original_path
    
    print(f"Found {len(unique_models)} unique 3D model references")
    
    # Calculate relative path from project root if not provided
    if not relative_3d_path:
        # Try to make dst_3d relative to current working directory
        try:
            cwd = os.getcwd()
            relative_3d_path = os.path.relpath(dst_3d, cwd)
        except (ValueError, OSError):
            # If relative path can't be calculated, use a default
            relative_3d_path = "lib/hw-parts/hw-parts.3d"
    
    # Normalize path separators to forward slashes (KiCad uses forward slashes)
    relative_3d_path = relative_3d_path.replace('\\', '/')
    
    os.makedirs(dst_3d, exist_ok=True)
    
    existing = set()
    if os.path.isdir(dst_3d):
        try:
            for root, dirs, files in os.walk(dst_3d):
                for f in files:
                    existing.add(f.lower())  # Case-insensitive comparison
        except (IOError, OSError):
            pass
    
    copied = []
    skipped = []
    errors = []
    not_found = []
    path_mapping = {}  # Maps original_path -> new_relative_path with ${KIPRJMOD}
    
    for resolved_path, original_path in unique_models.items():
        model_file = os.path.basename(resolved_path)
        
        # Find the actual source file
        src_file = find_model_file(resolved_path, src_dirs)
        if not src_file:
            print(f"  Not found: {original_path} (resolved: {resolved_path})")
            not_found.append(original_path)
            continue
        
        # Copy to flat structure in dst_3d (just filename, no subdirectories)
        dst_file = os.path.join(dst_3d, model_file)
        
        # Create new path with ${KIPRJMOD} prefix
        new_relative_path = f"${{KIPRJMOD}}/{relative_3d_path}/{model_file}"
        
        # Check if file already exists (case-insensitive)
        if os.path.exists(dst_file) and not overwrite:
            print(f"  Skipping existing 3D model: {model_file} (use --overwrite to replace)")
            skipped.append(model_file)
            # Still create mapping for footprint updates
            path_mapping[original_path] = new_relative_path
            continue
        
        try:
            shutil.copy2(src_file, dst_file)
            print(f"  Copied 3D model: {model_file}")
            copied.append(model_file)
            # Map original path to new relative path with ${KIPRJMOD}
            path_mapping[original_path] = new_relative_path
        except Exception as e:
            print(f"    Error copying {model_file}: {e}")
            errors.append(model_file)
    
    # Update footprint references if footprint files provided
    if footprint_files and path_mapping:
        print(f"\n=== Updating Footprint References ===")
        updated_count = 0
        for fp_path in footprint_files:
            if update_footprint_3d_references(fp_path, path_mapping):
                updated_count += 1
        if updated_count > 0:
            print(f"Updated {updated_count} footprint file(s) with new 3D model references")
    
    print(f"\nSummary:")
    print(f"  Copied: {len(copied)} 3D models")
    if skipped:
        print(f"  Skipped: {len(skipped)} existing 3D models")
    if not_found:
        print(f"  Not found: {len(not_found)} 3D models: {', '.join(not_found[:5])}{'...' if len(not_found) > 5 else ''}")
    if errors:
        print(f"  Errors: {len(errors)} 3D models failed to copy: {', '.join(errors)}")
    
    return len(errors) == 0, path_mapping


def infer_library_paths(src_dir: str) -> Tuple[Optional[str], Optional[str], List[str]]:
    """Infer symbol, footprint, and 3D model paths from source directory."""
    symbol_file = None
    pretty_dir = None
    
    if src_dir.endswith('.kicad_sym') and os.path.isfile(src_dir):
        symbol_file = src_dir
        base_name = os.path.splitext(os.path.basename(src_dir))[0]
        dir_path = os.path.dirname(src_dir)
        pretty_dir = os.path.join(dir_path, f"{base_name}.pretty")
    elif os.path.isdir(src_dir):
        try:
            for item in os.listdir(src_dir):
                if item.endswith('.kicad_sym'):
                    symbol_file = os.path.join(src_dir, item)
                    base_name = os.path.splitext(item)[0]
                    pretty_dir = os.path.join(src_dir, f"{base_name}.pretty")
                    break
        except (IOError, OSError):
            pass
    
    if symbol_file and not pretty_dir:
        base_name = os.path.splitext(os.path.basename(symbol_file))[0]
        dir_path = os.path.dirname(symbol_file)
        pretty_dir = os.path.join(dir_path, f"{base_name}.pretty")
    
    search_dir = os.path.dirname(symbol_file) if symbol_file else src_dir
    model_dirs = find_3d_model_dirs(search_dir)
    
    return symbol_file, pretty_dir, model_dirs


def list_library_contents(src_dir: str) -> None:
    """List symbols, footprints, and 3D models found in the source library."""
    print(f"=== Listing Contents of: {src_dir} ===\n")
    
    symbol_file, pretty_dir, model_dirs = infer_library_paths(src_dir)
    
    # List symbols
    if symbol_file and os.path.exists(symbol_file):
        symbols = parse_symbol_library(symbol_file)
        print(f"Symbols ({len(symbols)}):")
        for name, _ in sorted(symbols):
            print(f"  - {name}")
        print()
    else:
        print("Symbols: None found\n")
    
    # List footprints
    if pretty_dir and os.path.isdir(pretty_dir):
        footprints = get_footprint_files(pretty_dir)
        print(f"Footprints ({len(footprints)}):")
        for fp in sorted(footprints):
            print(f"  - {fp}")
        print()
    else:
        print("Footprints: None found\n")
    
    # List 3D models
    if pretty_dir and os.path.isdir(pretty_dir):
        footprints = get_footprint_files(pretty_dir)
        all_3d_paths = []
        for fp_file in footprints:
            fp_path = os.path.join(pretty_dir, fp_file)
            model_paths = extract_3d_model_paths(fp_path)
            # Extract original paths for display
            all_3d_paths.extend([orig for orig, _ in model_paths])
        
        unique_3d_paths = sorted(set(all_3d_paths))
        print(f"3D Models ({len(unique_3d_paths)}):")
        for model_path in unique_3d_paths:
            print(f"  - {model_path}")
        print()
    else:
        print("3D Models: None found\n")


def main():
    parser = argparse.ArgumentParser(
        description='Copy symbols, footprints, and 3D models from source KiCad libraries to destination.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Copy everything from a source directory (defaults to lib/hw-parts)
  ./copy-library.py ~/dev/pcb/bay-pcb/parts

  # List contents of source library
  ./copy-library.py ~/dev/pcb/bay-pcb/parts -l

  # Copy specific symbol and its related footprints and 3D models (positional)
  ./copy-library.py ~/dev/pcb/bay-pcb/parts Barrel_Jack_DC050-T

  # Copy specific symbol using --symbol flag
  ./copy-library.py ~/dev/pcb/bay-pcb/parts --symbol Barrel_Jack_DC050-T

  # Copy multiple specific symbols
  ./copy-library.py ~/dev/pcb/bay-pcb/parts --symbol Barrel_Jack_DC050-T --symbol ESP32-WROOM-32E-N8

  # Copy only symbols
  ./copy-library.py ~/dev/pcb/bay-pcb/parts --symbols

  # Copy with overwrite enabled
  ./copy-library.py ~/dev/pcb/bay-pcb/parts --overwrite
        """
    )
    
    parser.add_argument('source_dir', nargs='?',
                       help='Source directory or .kicad_sym file path')
    parser.add_argument('symbol_name', nargs='?',
                       help='Symbol name to copy (alternative to --symbol flag)')
    parser.add_argument('--source-dir', '-s', dest='source_dir_alt',
                       help='Source directory or .kicad_sym file path (alternative)')
    parser.add_argument('--target-dir', '-t',
                       help='Target directory (default: lib/hw-parts)')
    parser.add_argument('--symbols', action='store_true',
                       help='Copy only symbols')
    parser.add_argument('--footprints', action='store_true',
                       help='Copy only footprints')
    parser.add_argument('--3d-models', '--3d', dest='copy_3d_models', action='store_true',
                       help='Copy only 3D models')
    parser.add_argument('--overwrite', action='store_true',
                       help='Overwrite existing items instead of skipping')
    parser.add_argument('--list', '-l', action='store_true',
                       help='List symbols, footprints, and 3D models found in source library')
    parser.add_argument('--symbol', action='append', dest='symbols_to_copy',
                       help='Copy specific symbol(s) and their related footprints and 3D models (can be used multiple times)')
    
    args = parser.parse_args()
    
    # Determine source directory (positional takes precedence)
    source_dir = args.source_dir or args.source_dir_alt
    if not source_dir:
        parser.error('source_dir is required (as positional argument or --source-dir)')
    
    # Determine symbols to copy: positional symbol_name takes precedence over --symbol flags
    if args.symbol_name:
        symbols_to_copy = [args.symbol_name]
        # If --symbol flags are also provided, combine them
        if args.symbols_to_copy:
            symbols_to_copy.extend(args.symbols_to_copy)
    else:
        symbols_to_copy = args.symbols_to_copy
    
    # Handle list mode
    if args.list:
        list_library_contents(source_dir)
        return
    
    target_dir = os.path.abspath(args.target_dir or 'lib/hw-parts')
    
    symbol_file, pretty_dir, model_dirs = infer_library_paths(source_dir)
    
    if not symbol_file and not pretty_dir:
        print(f"Error: Could not find symbol library or footprint directory in: {source_dir}")
        sys.exit(1)
    
    target_symbol = os.path.join(target_dir, 'hw-parts.kicad_sym')
    target_pretty = os.path.join(target_dir, 'hw-parts.pretty')
    target_3d = os.path.join(target_dir, 'hw-parts.3d')
    
    # Calculate relative path for 3D models (from project root)
    relative_3d_path = os.path.join(args.target_dir or 'lib/hw-parts', 'hw-parts.3d').replace('\\', '/')
    
    # Extract library names for footprint reference updates
    src_lib_name = extract_library_name(symbol_file) if symbol_file else None
    dst_lib_name = extract_library_name(target_symbol)
    
    success = False
    all_3d_paths = []
    
    # Handle specific symbol copying
    if symbols_to_copy:
        if not symbol_file:
            print("Error: Symbol library not found. Cannot copy specific symbols.")
            sys.exit(1)
        
        print(f"\n=== Copying Specific Symbols: {', '.join(symbols_to_copy)} ===")
        
        # Get all symbols (including ones that might already exist) to find footprints
        all_symbols = parse_symbol_library(symbol_file)
        requested_symbols = [(name, text) for name, text in all_symbols if name in symbols_to_copy]
        
        if not requested_symbols:
            print("Error: None of the specified symbols found in source library.")
            sys.exit(1)
        
        # Copy symbols with library name updates
        sym_success, copied_symbols = merge_symbols(symbol_file, target_symbol, args.overwrite, symbols_to_copy, src_lib_name, dst_lib_name)
        # Note: sym_success can be False if all symbols already exist, but we still want to copy footprints
        if sym_success:
            success = True
        
        # Find and copy related footprints (use all requested symbols, not just copied ones)
        copied_footprint_files = []
        if pretty_dir:
            related_footprints = find_related_footprints(requested_symbols, pretty_dir)
            if related_footprints:
                print(f"\nFound {len(related_footprints)} related footprint(s): {', '.join(related_footprints)}")
                # Extract footprint names without extension for filtering
                fp_names = [fp.replace('.kicad_mod', '') for fp in related_footprints]
                fp_success, model_paths, copied_footprint_files = copy_footprints(pretty_dir, target_pretty, args.overwrite, fp_names)
                if fp_success:
                    success = True
                all_3d_paths.extend(model_paths)
            else:
                print("\nNo related footprints found.")
        
        # Copy 3D models
        if model_dirs and all_3d_paths:
            model_success, _ = copy_3d_models(model_dirs, target_3d, all_3d_paths, args.overwrite, copied_footprint_files, relative_3d_path)
            if model_success:
                success = True
        
        if success:
            print("\n=== Copy Complete ===")
        else:
            print("\nNo items were copied.")
            sys.exit(1)
        
        return
    
    # Normal copying mode (all or filtered by flags)
    any_flag = args.symbols or args.footprints or args.copy_3d_models
    
    should_copy_symbols = args.symbols or (not any_flag)
    should_copy_footprints = args.footprints or (not any_flag)
    should_copy_3d = args.copy_3d_models or (not any_flag)
    
    if should_copy_symbols and symbol_file:
        sym_success, _ = merge_symbols(symbol_file, target_symbol, args.overwrite, None, src_lib_name, dst_lib_name)
        if sym_success:
            success = True
    
    copied_footprint_files = []
    if should_copy_footprints and pretty_dir:
        fp_success, model_paths, copied_footprint_files = copy_footprints(pretty_dir, target_pretty, args.overwrite)
        if fp_success:
            success = True
        all_3d_paths.extend(model_paths)
    
    if should_copy_3d and model_dirs and all_3d_paths:
        model_success, _ = copy_3d_models(model_dirs, target_3d, all_3d_paths, args.overwrite, copied_footprint_files, relative_3d_path)
        if model_success:
            success = True
    
    if not success:
        print("\nNo items were copied.")
        sys.exit(1)
    
    print("\n=== Copy Complete ===")


if __name__ == '__main__':
    main()
