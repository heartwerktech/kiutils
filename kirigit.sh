#!/bin/bash

# Script to automatically find and run kiri with a .kicad_pro file in the current directory

# Find all .kicad_pro files in the current directory (non-recursive)
kicad_files=($(find . -maxdepth 1 -name "*.kicad_pro" -type f))

# Check how many files were found
if [ ${#kicad_files[@]} -eq 0 ]; then
	
	echo "Error: No .kicad_pro file found in the current directory"
	exit 1
	
elif [ ${#kicad_files[@]} -eq 1 ]; then
	
	# Exactly one file found - run kiri with it
	kiri "${kicad_files[0]}"
	
else
	
	# Multiple files found - use the first one
	echo "Multiple .kicad_pro files found. Using: ${kicad_files[0]}"
	kiri "${kicad_files[0]}"
	
fi

