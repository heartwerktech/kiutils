# tools 
(for kicad)


## open-kicad_pro
Finds KiCad executable, searches for .kicad_pro from current dir, opens project file, ensures schematic and PCB are opened, and fixes window positions.


## copy-library.py
Copies symbols, footprints, and 3D models from source KiCad libraries to destination. Automatically detects associated `.pretty` and `3D` directories, preserves linking, and merges while avoiding duplicates.

```bash
# Copy everything (defaults to lib/hw-parts)
./copy-library.py --source-dir ~/dev/pcb/bay-pcb/parts

# Copy only symbols or footprints
./copy-library.py --source-dir ~/path/to/source --symbols
./copy-library.py --source-dir ~/path/to/source --footprints
```


## copy-kicad_sch.py
!! Careful with this one not 100% tested. works usually but careful!

Copies a KiCad schematic sheet from one project to another, properly updating all references:
- Generates new UUID for the copied sheet
- Updates all instance paths to reference only the new project
- Removes old project paths
- Updates project names
- Auto-detects project name from .kicad_pro file
- Auto-completes .kicad_sch extension if omitted

```bash
# positional arguments (recommended)
./copy-kicad_sch.py ../old-project/sheets/mcu.kicad_sch sheets/mcu.kicad_sch
# or flags
./copy-kicad_sch.py --source ../old-project/sheets/mcu.kicad_sch --target sheets/mcu.kicad_sch
```