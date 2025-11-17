#!/bin/bash
# Clean workflow for splitting 3MF chess board

set -e  # Exit on error

echo "=== Cleaning previous extraction ==="
rm -rf 3D _rels Metadata Auxiliaries '[Content_Types].xml' 2>/dev/null || true

echo "=== Extracting 3MF archive ==="
unzip -o "Chess+board+ver+2.3mf"

echo "=== Running split script ==="
python split_3mf_x.py \
  --top-model 3D/3dmodel.model \
  --sub-model 3D/Objects/object_83.model \
  --object-id 5

echo "=== Creating new 3MF package ==="
OUTPUT="ChessBoard.split_$(date +%Y%m%d_%H%M%S).3mf"
zip -r -q "$OUTPUT" '[Content_Types].xml' 3D _rels Metadata Auxiliaries

echo "=== Attempting mesh repair with trimesh ==="
python3 repair_split_meshes.py "$OUTPUT" "${OUTPUT%.3mf}_repaired.3mf" 2>&1 | grep -E "(Object [0-9]+:|watertight|Repaired mesh)"

echo ""
echo "=== Done! ==="
echo "Split file: $OUTPUT"
echo "Repaired file: ${OUTPUT%.3mf}_repaired.3mf"
echo ""
echo "Note: trimesh may not fully repair complex bowl shapes."
echo "If needed, use Blender's 'Make Manifold' or online mesh repair."
ls -lh "$OUTPUT" "${OUTPUT%.3mf}_repaired.3mf" 2>/dev/null
