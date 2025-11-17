#!/usr/bin/env python3
"""Analyze the cap loop to understand floor vs wall sections."""
import sys
sys.path.insert(0, '/Users/pete/Downloads/tmp')

from split_3mf_x import *

# Load and split the mesh
tree, root, core_ns, namespaces = load_model(Path('3D/Objects/object_83.model'))
register_namespaces(namespaces)

resources = get_resources(root, core_ns)
target_object = find_object(resources, core_ns, '5')
mesh_el = target_object.find(qname(core_ns, 'mesh'))

vertices, triangles = read_mesh(mesh_el, core_ns)
xs = [v[0] for v in vertices]
x_split = 0.5 * (min(xs) + max(xs))

left, right, cap_loops = split_mesh(vertices, triangles, x_split)

if cap_loops:
    loop_points, attrs = cap_loops[0]
    print(f"Loop has {len(loop_points)} points")
    print(f"\nAnalyzing Z changes along loop:")

    for i in range(min(len(loop_points), 250)):
        pt = loop_points[i]
        next_pt = loop_points[(i+1) % len(loop_points)]

        z_change = abs(next_pt[2] - pt[2])
        segment_type = "WALL" if z_change > 0.5 else "floor"

        if i % 20 == 0 or segment_type == "WALL":
            print(f"  [{i:3d}] Y={pt[1]:7.2f} Z={pt[2]:7.2f} → dZ={z_change:5.2f} {segment_type}")
