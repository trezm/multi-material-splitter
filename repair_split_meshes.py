#!/usr/bin/env python3
"""
Repair split 3MF meshes using trimesh to close holes and fix non-manifold edges.
"""
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    import trimesh
    import numpy as np
except ImportError:
    print("ERROR: trimesh not installed. Run: pip install trimesh")
    sys.exit(1)


def repair_mesh_in_model_file(model_path):
    """Repair all meshes in a 3MF model file using trimesh."""
    tree = ET.parse(model_path)
    root = tree.getroot()
    ns = {'': 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'}

    ET.register_namespace('', ns[''])

    for obj in root.findall('.//object', ns):
        mesh_el = obj.find('mesh', ns)
        if mesh_el is None:
            continue

        # Read vertices
        vertices_el = mesh_el.find('vertices', ns)
        vertices = []
        for v in vertices_el.findall('vertex', ns):
            vertices.append([
                float(v.get('x')),
                float(v.get('y')),
                float(v.get('z'))
            ])

        # Read faces
        triangles_el = mesh_el.find('triangles', ns)
        faces = []
        for t in triangles_el.findall('triangle', ns):
            faces.append([
                int(t.get('v1')),
                int(t.get('v2')),
                int(t.get('v3'))
            ])

        if not vertices or not faces:
            continue

        # Create trimesh object
        mesh = trimesh.Trimesh(vertices=np.array(vertices), faces=np.array(faces))

        print(f"Object {obj.get('id')}: {len(vertices)} verts, {len(faces)} faces")
        print(f"  Is watertight: {mesh.is_watertight}")
        print(f"  Is manifold: {mesh.is_winding_consistent}")

        # Repair mesh
        needs_repair = not mesh.is_watertight
        if needs_repair:
            print(f"  Repairing non-watertight mesh...")
            trimesh.repair.fill_holes(mesh)
            trimesh.repair.fix_normals(mesh)
            trimesh.repair.fix_inversion(mesh)

            print(f"  After repair: watertight={mesh.is_watertight}")

            # Write repaired mesh back to XML
            if mesh.is_watertight:
                # Clear old vertices and triangles
                for child in list(mesh_el):
                    mesh_el.remove(child)

                # Write repaired vertices
                vertices_el = ET.SubElement(mesh_el, '{' + ns[''] + '}vertices')
                for vertex in mesh.vertices:
                    v_el = ET.SubElement(vertices_el, '{' + ns[''] + '}vertex')
                    v_el.set('x', f"{vertex[0]:.6f}")
                    v_el.set('y', f"{vertex[1]:.6f}")
                    v_el.set('z', f"{vertex[2]:.6f}")

                # Write repaired triangles
                triangles_el = ET.SubElement(mesh_el, '{' + ns[''] + '}triangles')
                for face in mesh.faces:
                    t_el = ET.SubElement(triangles_el, '{' + ns[''] + '}triangle')
                    t_el.set('v1', str(face[0]))
                    t_el.set('v2', str(face[1]))
                    t_el.set('v3', str(face[2]))

                print(f"  ✓ Mesh repaired and updated")
            else:
                print(f"  WARNING: Could not fully repair mesh")

    # Write modified XML
    tree.write(model_path, encoding='utf-8', xml_declaration=True)
    print(f"Saved: {model_path}")


def main():
    if len(sys.argv) < 2:
        print("Usage: python repair_split_meshes.py <input.3mf> [output.3mf]")
        sys.exit(1)

    input_file = Path(sys.argv[1])
    output_file = Path(sys.argv[2]) if len(sys.argv) > 2 else input_file.with_stem(f"{input_file.stem}_repaired")

    if not input_file.exists():
        print(f"ERROR: File not found: {input_file}")
        sys.exit(1)

    print(f"Repairing meshes in: {input_file}")

    with TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)

        # Extract 3MF
        with zipfile.ZipFile(input_file, 'r') as zf:
            zf.extractall(tmpdir)

        # Repair model files
        for model_file in tmpdir.rglob("*.model"):
            repair_mesh_in_model_file(model_file)

        # Repack 3MF
        with zipfile.ZipFile(output_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for file in tmpdir.rglob("*"):
                if file.is_file():
                    zf.write(file, file.relative_to(tmpdir))

    print(f"\nRepaired mesh saved to: {output_file}")


if __name__ == "__main__":
    main()
