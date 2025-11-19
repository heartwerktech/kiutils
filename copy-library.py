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
import copy
from typing import List, Tuple, Optional

# Add kiutils submodule to path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
KIUTILS_PATH = os.path.join(SCRIPT_DIR, 'kiutils', 'src')
if os.path.exists(KIUTILS_PATH):
    sys.path.insert(0, KIUTILS_PATH)

try:
    from kiutils.symbol import SymbolLib, Symbol
    KIUTILS_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Could not import kiutils: {e}")
    print("Falling back to manual parsing (not recommended)")
    KIUTILS_AVAILABLE = False


def parse_symbol_library(file_path: str) -> List[Tuple[str, Symbol]]:
    """Parse a KiCad symbol library file and extract symbols using kiutils."""
    if not KIUTILS_AVAILABLE:
        raise ImportError("kiutils is not available. Cannot parse symbol library.")
    
    try:
        lib = SymbolLib.from_file(file_path)
        # Return list of (entry_name, Symbol) tuples
        symbols = []
        for symbol in lib.symbols:
            # Get the entry name (symbol name without library nickname)
            entry_name = symbol.entryName
            symbols.append((entry_name, symbol))
        return symbols
    except Exception as e:
        print(f"Error reading symbol library {file_path}: {e}")
        return []


def extract_footprint_references(symbol: Symbol) -> List[str]:
    """Extract footprint references from a symbol definition."""
    footprints = []
    # Look for property with key "Footprint"
    for prop in symbol.properties:
        if prop.key == "Footprint" and prop.value:
            footprint_ref = prop.value.strip()
            if ':' in footprint_ref:
                # Extract just the footprint name after the colon
                footprint_ref = footprint_ref.split(':', 1)[1]
            footprints.append(footprint_ref)
    return footprints


def update_symbol_footprint_library(symbol: Symbol, src_lib_name: str, dst_lib_name: str) -> Symbol:
    """Update footprint library references in symbol.
    
    Args:
        symbol: The Symbol object
        src_lib_name: Source library name 
        dst_lib_name: Destination library name (e.g., "hw-parts")
    
    Returns:
        Updated Symbol object with footprint library references replaced
    """
    # Update footprint properties
    for prop in symbol.properties:
        if prop.key == "Footprint" and prop.value:
            footprint_ref = prop.value.strip()
            if ':' in footprint_ref:
                lib_name, footprint_name = footprint_ref.split(':', 1)
                # Replace source library name with destination library name
                if lib_name == src_lib_name:
                    prop.value = f'{dst_lib_name}:{footprint_name}'
    
    return symbol


def extract_library_name(file_path: str) -> str:
    """Extract library name from a symbol library file path.
    
    For example: /path/to/oldlib.kicad_sym -> hw-parts
    """
    basename = os.path.basename(file_path)
    if basename.endswith('.kicad_sym'):
        return basename[:-10]  # Remove .kicad_sym extension
    return basename


def get_or_create_library_header(file_path: str) -> Tuple[str, Optional[str]]:
    """Get library header info (version, generator) from a KiCad symbol library.
    
    Returns:
        Tuple of (version, generator). If file doesn't exist, returns defaults.
    """
    if not os.path.exists(file_path) or not KIUTILS_AVAILABLE:
        from kiutils.misc.config import KIUTILS_CREATE_NEW_VERSION_STR
        return (KIUTILS_CREATE_NEW_VERSION_STR, "kicad_symbol_editor")
    
    try:
        lib = SymbolLib.from_file(file_path)
        return (lib.version, lib.generator)
    except Exception:
        from kiutils.misc.config import KIUTILS_CREATE_NEW_VERSION_STR
        return (KIUTILS_CREATE_NEW_VERSION_STR, "kicad_symbol_editor")


def merge_symbols(src_path: str, dst_path: str, overwrite: bool = False, symbol_filter: Optional[List[str]] = None, src_lib_name: Optional[str] = None, dst_lib_name: Optional[str] = None) -> Tuple[bool, List[Tuple[str, Symbol]]]:
    """Merge symbols from source library into destination library using kiutils.
    
    Args:
        src_path: Path to source symbol library file
        dst_path: Path to destination symbol library file
        overwrite: Whether to overwrite existing symbols
        symbol_filter: Optional list of symbol names to copy
        src_lib_name: Optional source library name for footprint reference updates
        dst_lib_name: Optional destination library name for footprint reference updates
    
    Returns:
        Tuple of (success, list of (symbol_name, Symbol) tuples for copied symbols)
    """
    if not KIUTILS_AVAILABLE:
        raise ImportError("kiutils is not available. Cannot merge symbol libraries.")
    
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
        src_symbols = [(name, symbol) for name, symbol in src_symbols if name in symbol_filter_set]
        if not src_symbols:
            print(f"Error: None of the specified symbols found in source library")
            return False, []
        print(f"Filtering to {len(src_symbols)} specified symbol(s)")
    else:
        print(f"Found {len(src_symbols)} symbols in source library")
    
    # Load or create destination library
    if os.path.exists(dst_path):
        dst_lib = SymbolLib.from_file(dst_path)
        existing_names = {symbol.entryName for symbol in dst_lib.symbols}
        print(f"Found {len(existing_names)} existing symbols in destination library")
    else:
        version, generator = get_or_create_library_header(dst_path)
        dst_lib = SymbolLib(version=version, generator=generator)
        existing_names = set()
        print("Creating new destination library")
    
    symbols_dict = {symbol.entryName: symbol for symbol in dst_lib.symbols}
    skipped = []
    copied_symbols = []
    
    # Update footprint library references if library names provided
    for name, symbol in src_symbols:
        # Create a copy of the symbol to avoid modifying the original
        symbol_copy = copy.deepcopy(symbol)
        
        # Update footprint library references
        if src_lib_name and dst_lib_name:
            symbol_copy = update_symbol_footprint_library(symbol_copy, src_lib_name, dst_lib_name)
        
        if name in existing_names:
            if overwrite:
                print(f"  Overwriting existing symbol: {name}")
                symbols_dict[name] = symbol_copy
                copied_symbols.append((name, symbol_copy))
            else:
                print(f"  Skipping existing symbol: {name} (use --overwrite to replace)")
                skipped.append(name)
        else:
            print(f"  Adding new symbol: {name}")
            symbols_dict[name] = symbol_copy
            copied_symbols.append((name, symbol_copy))
    
    if len(symbols_dict) == len(existing_names) and not overwrite:
        print("No new symbols to add.")
        return False, []
    
    # Update destination library with merged symbols
    dst_lib.symbols = [symbols_dict[name] for name in sorted(symbols_dict.keys())]
    
    print(f"\nWriting {len(dst_lib.symbols)} symbols to destination library...")
    
    dst_dir = os.path.dirname(dst_path)
    if dst_dir:
        os.makedirs(dst_dir, exist_ok=True)
    
    try:
        dst_lib.to_file(dst_path)
    except Exception as e:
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


def find_related_footprints(symbols: List[Tuple[str, Symbol]], pretty_dir: str) -> List[str]:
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
    
    for symbol_name, symbol in symbols:
        # Extract footprint references from symbol
        footprint_refs = extract_footprint_references(symbol)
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


def is_snapeda_directory(src_dir: str) -> bool:
    """Check if a directory is a SnapEDA-style download directory.
    
    SnapEDA directories contain:
    - One .kicad_sym file
    - One or more .kicad_mod files
    - One or more .step files
    All in the same directory (not in .pretty or .3d subdirectories).
    """
    if not os.path.isdir(src_dir):
        return False
    
    try:
        items = os.listdir(src_dir)
        has_sym = any(f.endswith('.kicad_sym') for f in items)
        has_mod = any(f.endswith('.kicad_mod') for f in items)
        has_step = any(f.endswith('.step') or f.endswith('.STEP') for f in items)
        
        # Check that it's NOT a standard KiCad library structure
        has_pretty = any(os.path.isdir(os.path.join(src_dir, f)) and f.endswith('.pretty') for f in items)
        has_3d_dir = any(os.path.isdir(os.path.join(src_dir, f)) and (f.endswith('.3d') or f == '3D') for f in items)
        
        # SnapEDA structure: has sym/mod/step files directly, but no .pretty or .3d directories
        return has_sym and has_mod and has_step and not has_pretty and not has_3d_dir
    except (IOError, OSError):
        return False


def find_snapeda_files(src_dir: str) -> Tuple[Optional[str], List[str], List[str]]:
    """Find symbol, footprint, and 3D model files in a SnapEDA directory.
    
    Returns:
        Tuple of (symbol_file, list of footprint files, list of 3D model files)
    """
    if not os.path.isdir(src_dir):
        return None, [], []
    
    try:
        items = os.listdir(src_dir)
        symbol_file = None
        footprint_files = []
        step_files = []
        
        for item in items:
            item_path = os.path.join(src_dir, item)
            if item.endswith('.kicad_sym'):
                symbol_file = item_path
            elif item.endswith('.kicad_mod'):
                footprint_files.append(item_path)
            elif item.endswith('.step') or item.endswith('.STEP'):
                step_files.append(item_path)
        
        return symbol_file, footprint_files, step_files
    except (IOError, OSError):
        return None, [], []


def add_3d_model_to_footprint(footprint_path: str, step_file: str, relative_3d_path: str) -> bool:
    """Add a 3D model reference to a footprint file.
    
    Args:
        footprint_path: Path to footprint file to update
        step_file: Path to the .step file (will extract basename)
        relative_3d_path: Relative path from project root to 3D directory (e.g., "lib/hw-parts/hw-parts.3d")
    
    Returns:
        True if file was updated, False otherwise
    """
    step_basename = os.path.basename(step_file)
    model_path = f"${{KIPRJMOD}}/{relative_3d_path}/{step_basename}"
    
    try:
        with open(footprint_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except (IOError, OSError):
        return False
    
    # Check if model reference already exists
    if f'(model "{model_path}"' in content or f'(model "{step_basename}"' in content:
        return False  # Already has a reference
    
    # Find the end of the footprint definition (before the closing parenthesis)
    # We'll add the model reference before the last closing paren
    lines = content.split('\n')
    
    # Find the last non-empty line that's not just whitespace
    last_content_line = len(lines) - 1
    while last_content_line >= 0 and not lines[last_content_line].strip():
        last_content_line -= 1
    
    if last_content_line < 0:
        return False
    
    # Insert model reference before the last closing paren
    # Format: (model "${KIPRJMOD}/lib/hw-parts/hw-parts.3d/file.step")
    indent = '  '  # Standard KiCad indentation
    model_line = f'{indent}(model "{model_path}")'
    
    # Insert before the last line (which should be the closing paren)
    lines.insert(last_content_line, model_line)
    
    try:
        with open(footprint_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        return True
    except (IOError, OSError):
        return False


def copy_from_snapeda(src_dir: str, target_dir: str, overwrite: bool = False, relative_3d_path: Optional[str] = None) -> bool:
    """Copy symbols, footprints, and 3D models from a SnapEDA directory.
    
    Args:
        src_dir: SnapEDA directory containing .kicad_sym, .kicad_mod, and .step files
        target_dir: Target library directory (e.g., lib/hw-parts)
        overwrite: Whether to overwrite existing files
        relative_3d_path: Relative path from project root to 3D directory
    
    Returns:
        True if successful, False otherwise
    """
    if not is_snapeda_directory(src_dir):
        return False
    
    print(f"\n=== Detected SnapEDA Directory Structure ===")
    print(f"Source: {src_dir}")
    
    symbol_file, footprint_files, step_files = find_snapeda_files(src_dir)
    
    if not symbol_file:
        print("Error: No .kicad_sym file found in SnapEDA directory")
        return False
    
    if not footprint_files:
        print("Error: No .kicad_mod files found in SnapEDA directory")
        return False
    
    if not step_files:
        print("Warning: No .step files found in SnapEDA directory")
    
    # Setup target paths
    target_symbol = os.path.join(target_dir, 'hw-parts.kicad_sym')
    target_pretty = os.path.join(target_dir, 'hw-parts.pretty')
    target_3d = os.path.join(target_dir, 'hw-parts.3d')
    
    # Calculate relative 3D path if not provided
    if not relative_3d_path:
        try:
            cwd = os.getcwd()
            relative_3d_path = os.path.relpath(target_3d, cwd)
        except (ValueError, OSError):
            relative_3d_path = "lib/hw-parts/hw-parts.3d"
    
    # Normalize path separators
    relative_3d_path = relative_3d_path.replace('\\', '/')
    
    success = False
    
    # Extract library names for footprint reference updates
    src_lib_name = extract_library_name(symbol_file)
    dst_lib_name = extract_library_name(target_symbol)
    
    # 1. Copy symbols
    print(f"\n=== Copying Symbols ===")
    sym_success, copied_symbols = merge_symbols(symbol_file, target_symbol, overwrite, None, src_lib_name, dst_lib_name)
    if sym_success:
        success = True
    
    # 2. Copy footprints
    print(f"\n=== Copying Footprints ===")
    os.makedirs(target_pretty, exist_ok=True)
    
    copied_footprint_paths = []
    for fp_src in footprint_files:
        fp_basename = os.path.basename(fp_src)
        fp_dst = os.path.join(target_pretty, fp_basename)
        
        if os.path.exists(fp_dst) and not overwrite:
            print(f"  Skipping existing footprint: {fp_basename} (use --overwrite to replace)")
            copied_footprint_paths.append(fp_dst)  # Still add to list for 3D model updates
            continue
        
        try:
            shutil.copy2(fp_src, fp_dst)
            print(f"  Copied footprint: {fp_basename}")
            copied_footprint_paths.append(fp_dst)
            success = True
        except Exception as e:
            print(f"    Error copying {fp_basename}: {e}")
    
    # 3. Copy 3D models and update footprint references
    if step_files:
        print(f"\n=== Copying 3D Models ===")
        os.makedirs(target_3d, exist_ok=True)
        
        # Map step files to footprints (try to match by name)
        footprint_basenames = {os.path.basename(fp).replace('.kicad_mod', '') for fp in footprint_files}
        
        for step_src in step_files:
            step_basename = os.path.basename(step_src)
            step_dst = os.path.join(target_3d, step_basename)
            
            if os.path.exists(step_dst) and not overwrite:
                print(f"  Skipping existing 3D model: {step_basename} (use --overwrite to replace)")
            else:
                try:
                    shutil.copy2(step_src, step_dst)
                    print(f"  Copied 3D model: {step_basename}")
                    success = True
                except Exception as e:
                    print(f"    Error copying {step_basename}: {e}")
                    continue
            
            # Try to add 3D model reference to related footprints
            # Match by checking if step filename contains footprint name or vice versa
            step_base = os.path.splitext(step_basename)[0]
            matched = False
            for fp_path in copied_footprint_paths:
                fp_base = os.path.splitext(os.path.basename(fp_path))[0]
                # Check if names are related (step name might be part of footprint name or vice versa)
                if step_base in fp_base or fp_base in step_base or step_base.lower() == fp_base.lower():
                    if add_3d_model_to_footprint(fp_path, step_basename, relative_3d_path):
                        print(f"  Added 3D model reference to footprint: {os.path.basename(fp_path)}")
                    matched = True
                    break
            
            # Also try to match all step files to all footprints if no match found
            # (sometimes SnapEDA uses different naming conventions)
            if not matched and len(step_files) == 1 and len(copied_footprint_paths) == 1:
                # One-to-one mapping: just add it
                if add_3d_model_to_footprint(copied_footprint_paths[0], step_basename, relative_3d_path):
                    print(f"  Added 3D model reference to footprint: {os.path.basename(copied_footprint_paths[0])}")
    
    return success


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
    
    # Check if this is a SnapEDA directory
    if is_snapeda_directory(src_dir):
        print("Detected SnapEDA directory structure\n")
        symbol_file, footprint_files, step_files = find_snapeda_files(src_dir)
        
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
        if footprint_files:
            print(f"Footprints ({len(footprint_files)}):")
            for fp in sorted([os.path.basename(f) for f in footprint_files]):
                print(f"  - {fp}")
            print()
        else:
            print("Footprints: None found\n")
        
        # List 3D models
        if step_files:
            print(f"3D Models ({len(step_files)}):")
            for step in sorted([os.path.basename(f) for f in step_files]):
                print(f"  - {step}")
            print()
        else:
            print("3D Models: None found\n")
        return
    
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

  # Copy from SnapEDA directory (auto-detected)
  ./copy-library.py lib/snapeda/TL3340AF160QG

  # List contents of source library
  ./copy-library.py ~/dev/pcb/bay-pcb/parts -l

  # List contents of SnapEDA directory
  ./copy-library.py lib/snapeda/TL3340AF160QG -l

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
    
    # Check if this is a SnapEDA directory structure
    if is_snapeda_directory(source_dir):
        # Calculate relative path for 3D models (from project root)
        relative_3d_path = os.path.join(args.target_dir or 'lib/hw-parts', 'hw-parts.3d').replace('\\', '/')
        
        success = copy_from_snapeda(source_dir, target_dir, args.overwrite, relative_3d_path)
        if success:
            print("\n=== Copy Complete ===")
        else:
            print("\nCopy failed or no items were copied.")
            sys.exit(1)
        return
    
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
        requested_symbols = [(name, symbol) for name, symbol in all_symbols if name in symbols_to_copy]
        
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
