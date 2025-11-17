# 3MF Chess Board Splitter

Split 3D chess board models along the X-axis for easier printing.

## Quick Start

```bash
./split_workflow.sh
```

This will:
1. Extract `Chess+board+ver+2.3mf`
2. Split object #5 along the X-axis at x=0
3. Create two 3MF files:
   - `ChessBoard.split_YYYYMMDD_HHMMSS.3mf` - Clean split (no caps)
   - `ChessBoard.split_YYYYMMDD_HHMMSS_repaired.3mf` - With trimesh repair attempt

## Files

- **split_3mf_x.py** - Main splitting logic with mesh clipping
- **earcut_helper.py** - Polygon triangulation helper
- **split_workflow.sh** - Automated workflow script
- **repair_split_meshes.py** - Mesh repair using trimesh
- **Chess+board+ver+2.3mf** - Original chess board model

## Known Issues

### Bowl-Shaped Geometry
The chess board is bowl-shaped (open at top for PCB). After splitting:
- ✅ Floor geometry is preserved correctly
- ✅ Checkerboard colors remain intact
- ⚠️ Meshes have open edges at the cut plane (non-manifold)

### Mesh Repair
The included `trimesh` repair cannot fully fix the complex bowl geometry.

**Recommended solutions:**
1. **Blender** (free, macOS compatible):
   - Import 3MF → Enable "3D Print Toolbox" addon
   - Select object → 3D Print → "Make Manifold"
   - Export back to 3MF or STL

2. **Online Tools**:
   - [Microsoft 3D Model Repair](https://tools3d.azurewebsites.net)
   - [Formware STL Repair](https://www.formware.co/OnlineStlRepair)

## Technical Details

### Why No Caps?
Early attempts to cap the cut surface created unwanted geometry that:
- Filled the interior space (blocking PCB insertion)
- Created non-printable artifacts

The body mesh already preserves the floor from the clipping operation (88/59 bottom vertices), so caps are unnecessary except to close the open edge at the cut plane.

### Deduplication Strategy
The script uses lexicographic ordering to deduplicate boundary segments:
```python
if (p0[1], p0[2]) > (p1[1], p1[2]):
    p0, p1 = p1, p0
```

This ensures each edge at the cut plane is stored exactly once with consistent direction.

## Dependencies

```bash
pip install trimesh  # For mesh repair (optional but recommended)
```

The splitting script only requires Python 3 standard library.

## Customization

To split a different object or at a different position, edit `split_workflow.sh`:

```bash
python split_3mf_x.py \
  --top-model 3D/3dmodel.model \
  --sub-model 3D/Objects/YOUR_OBJECT.model \
  --object-id YOUR_ID
```

Or use the script directly:
```bash
python split_3mf_x.py --help
```
