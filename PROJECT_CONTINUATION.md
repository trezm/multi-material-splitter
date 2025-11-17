# Project Continuation Guide

**Date:** 2025-11-17
**Project:** 3MF Chess Board Splitter with Mesh Repair

## Quick Context

This project splits a 3D chess board model (3MF format) along the X-axis for easier 3D printing. The chess board is bowl-shaped (open at top for PCB insertion) and prints upside-down so the checkerboard is the flat bottom surface.

## Current State

### Completed Work
- ✅ Fixed segment deduplication bug (was creating vertices with odd degree)
- ✅ Removed problematic cap generation for bowl-shaped geometry
- ✅ Created trimesh-based mesh repair script
- ✅ Built automated workflow script (`split_workflow.sh`)
- ✅ Set up git repository with proper .gitignore
- ✅ Created comprehensive README documentation

### Key Files
- `split_3mf_x.py` - Core splitting logic with mesh clipping
- `repair_split_meshes.py` - Trimesh-based repair (has limitations)
- `split_workflow.sh` - One-command automated workflow
- `earcut_helper.py` - Polygon triangulation helper
- `Chess+board+ver+2.3mf` - Original chess board model
- `.gitignore` - Excludes temp files and generated outputs
- `README.md` - Complete documentation

### Git Status
Repository initialized with initial commit (5bdfa83):
```
7 files committed
Untracked: [Content_Types].xml, analyze_loop.py (temp/debug files)
```

## Current Issue: Non-Manifold Meshes

### The Problem
The split creates clean geometry but leaves **open edges at the cut plane** (non-manifold). This causes PrusaSlicer to report:
- "There is an object with no extrusions in the first layer"
- Empty layer warnings

### Why Caps Were Removed
Early attempts to cap the cut surface created unwanted geometry that:
- Filled the bowl's interior (blocking PCB insertion)
- Created the wrong profile: |==| instead of |__|
- Made non-printable artifacts

The body mesh already preserves the floor correctly (88/59 bottom vertices on left/right halves).

### Solution Required
**External mesh repair needed.** The trimesh repair script runs but cannot fully fix complex bowl geometry:
```
Object 5: 170970 verts, 56990 faces
  Is watertight: False
  After repair: watertight=False
```

## How to Continue Work

### Option 1: Use External Repair (Recommended)
1. Run the workflow: `./split_workflow.sh`
2. Import the generated `ChessBoard.split_*.3mf` into Blender
3. Enable "3D Print Toolbox" addon
4. Select object → 3D Print → "Make Manifold"
5. Export back to 3MF or STL
6. Test in PrusaSlicer

### Option 2: Improve Automated Capping
If you want to fix capping in the script itself:

**Key insight:** The floor geometry IS preserved by `clip_polygon()`. The challenge is capping ONLY the floor without creating interior walls.

**Approach to try:**
1. Extract boundary segments at cut plane (already working)
2. Project segments onto XY plane and find loops
3. Identify which loop(s) represent the floor perimeter vs interior holes
4. Cap ONLY the outermost floor loop with correct orientation
5. Test with simple rectangular test case first

**Relevant code sections:**
- `split_3mf_x.py:687-716` - Segment deduplication
- `split_3mf_x.py:724-734` - Bottom vertex diagnostics
- `split_3mf_x.py:829-834` - Current no-caps mode

### Option 3: Alternative Splitting Approach
Consider plane-based splitting with different geometry libraries:
- PyMesh (more robust hole filling)
- Open3D (better manifold repair)
- CGAL Python bindings (industrial-strength geometry processing)

## Running the Project

### Dependencies
```bash
pip install trimesh  # Optional, for repair attempts
```

The splitting script only requires Python 3 standard library.

### Quick Start
```bash
./split_workflow.sh
```

This will:
1. Extract `Chess+board+ver+2.3mf`
2. Split object #5 along X-axis at x=0
3. Create two output files:
   - `ChessBoard.split_YYYYMMDD_HHMMSS.3mf` - Clean split (no caps)
   - `ChessBoard.split_YYYYMMDD_HHMMSS_repaired.3mf` - With trimesh repair attempt

### Customization
To split different objects or positions, edit `split_workflow.sh`:
```bash
python split_3mf_x.py \
  --top-model 3D/3dmodel.model \
  --sub-model 3D/Objects/YOUR_OBJECT.model \
  --object-id YOUR_ID
```

## Technical Details

### Why Deduplication Works
For a watertight mesh, each interior edge is shared by exactly 2 triangles. At the cut plane:
- Triangles intersecting the plane contribute their cut segments
- Shared edges appear once per triangle = 2 total
- Using lexicographic ordering `(p0[1], p0[2]) > (p1[1], p1[2])` to normalize direction
- Storing only first occurrence gives us the TRUE boundary (degree 2 for all vertices)

### Bowl Geometry Characteristics
```
Chess board profile from cut side: |__|
- Open at top for PCB insertion
- Checkerboard floor at bottom (preserved by clipping)
- Walls around perimeter (shouldn't be capped)
- Prints upside-down (checkerboard becomes clean flat bottom)
```

### Mesh Statistics After Split
```
Left mesh body: 56990 triangles
  Z range: -9.46 to 9.46mm
  Bottom vertices: 88

Right mesh body: (similar)
  Bottom vertices: 59
```

## Background Shell Commands

Two background shells are currently running from previous session:
- `bd3588` - Full workflow output (tail -20)
- `bb4c07` - Watching for cap loop detection

You can check their output with:
```bash
# List all background shells
/bashes

# Check output of specific shell
BashOutput tool with bash_id
```

## Resources

### Documentation
- README.md - Complete usage guide
- This file - Continuation context

### Online Mesh Repair Tools
- [Microsoft 3D Model Repair](https://tools3d.azurewebsites.net)
- [Formware STL Repair](https://www.formware.co/OnlineStlRepair)

### Blender Approach
1. Import 3MF
2. Edit → Preferences → Add-ons → Enable "3D Print Toolbox"
3. Select object → Sidebar (N) → 3D Print tab
4. Click "Make Manifold"
5. Export

## Key Learnings

1. **Segment deduplication is critical** - Without it, vertices have odd degree and loops can't close
2. **Bowl-shaped geometry is complex** - Simple capping strategies create unwanted fills
3. **Body mesh preserves floor** - The clipping operation already maintains bottom geometry
4. **Trimesh has limitations** - Can't repair complex open bowl shapes
5. **External tools work better** - Blender's Make Manifold handles complex cases

## Next Session Goals

1. Test Blender "Make Manifold" on generated splits
2. If that works, document the complete end-to-end workflow
3. If not, investigate alternative capping approaches or geometry libraries
4. Consider creating a Python-based Blender automation script

## Questions to Explore

- Can we detect "floor loops" vs "wall loops" by analyzing segment Z-variance?
- Would projecting segments to XY plane and doing 2D analysis help?
- Is there a way to use the original triangle attributes to identify floor geometry?
- Could we use the top-level model metadata to understand object intent?

## Contact/Handoff

This project was developed through iterative problem-solving with Claude Code. The main challenge remains closing the open edges at the cut plane for complex bowl-shaped geometry while preserving the intentional open-top design.

The current approach (no-caps + external repair) is functional but requires manual intervention. An ideal solution would automate proper floor-only capping within the Python script.
