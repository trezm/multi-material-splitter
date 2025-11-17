#!/usr/bin/env python3
"""
Split a 3MF mesh object into left/right halves along the X axis while
keeping wrapper objects and build items in sync for Bambu Studio / PrusaSlicer.
"""

from __future__ import annotations

import argparse
import copy
import math
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from earcut_helper import earcut as earcut_triangulate


TOLERANCE = 1e-9
AREA_TOLERANCE = 1e-12
POINT_ROUND_DIGITS = 6

Point3D = Tuple[float, float, float]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Split a mesh object inside a 3MF sub-model along the X axis and "
            "update the top-level model wrappers/build items."
        )
    )
    parser.add_argument("--top-model", required=True, help="Path to 3D/3dmodel.model")
    parser.add_argument("--sub-model", required=True, help="Path to the 3D/Objects/*.model file")
    parser.add_argument("--object-id", required=True, help="Object id within the sub-model to split")
    return parser.parse_args()


def capture_namespaces(path: Path) -> Dict[str, str]:
    namespaces: Dict[str, str] = {}
    for event, elem in ET.iterparse(path, events=("start-ns",)):
        prefix, uri = elem
        prefix = prefix or ""
        namespaces.setdefault(prefix, uri)
    return namespaces


def register_namespaces(namespaces: Dict[str, str]) -> None:
    for prefix, uri in namespaces.items():
        ET.register_namespace(prefix, uri)


def extract_namespace(tag: str) -> str:
    if tag.startswith("{") and "}" in tag:
        return tag[1 : tag.index("}")]
    raise ValueError(f"Tag '{tag}' does not contain a namespace.")


def qname(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def normalize_model_path(path_value: str) -> str:
    return path_value.replace("\\", "/").lstrip("/")


def is_int_string(value: str) -> bool:
    return value.isdigit()


def next_free_id(existing_ids: Iterable[str]) -> str:
    existing_set = set(filter(None, existing_ids))
    numeric_ids = [int(v) for v in existing_set if is_int_string(v)]
    candidate = (max(numeric_ids) + 1) if numeric_ids else 1
    while str(candidate) in existing_set:
        candidate += 1
    return str(candidate)


def assign_new_uuid(element: ET.Element, prod_ns: Optional[str]) -> None:
    if not prod_ns:
        return
    key = qname(prod_ns, "UUID")
    if key in element.attrib:
        element.set(key, str(uuid.uuid4()))


@dataclass
class TriangleData:
    indices: Tuple[int, int, int]
    attrs: Dict[str, str]


@dataclass
class SegmentData:
    start: Point3D
    end: Point3D
    attrs: Dict[str, str]


class MeshAccumulator:
    def __init__(self) -> None:
        self.vertices: List[Tuple[float, float, float]] = []
        self.triangles: List[TriangleData] = []

    def add_triangle(self, tri_points: Sequence[Tuple[float, float, float]], attrs: Dict[str, str]) -> None:
        # Validate triangle has non-zero area before adding
        area = triangle_area(tri_points)
        if area <= AREA_TOLERANCE:
            return  # Skip degenerate triangles

        base_index = len(self.vertices)
        self.vertices.extend(tri_points)
        new_indices = (base_index, base_index + 1, base_index + 2)
        self.triangles.append(TriangleData(new_indices, dict(attrs)))

    def has_geometry(self) -> bool:
        return bool(self.triangles)


def read_mesh(mesh_el: ET.Element, core_ns: str) -> Tuple[List[Tuple[float, float, float]], List[TriangleData]]:
    vertices_tag = qname(core_ns, "vertices")
    triangles_tag = qname(core_ns, "triangles")
    vertex_tag = qname(core_ns, "vertex")
    triangle_tag = qname(core_ns, "triangle")

    vertices_el = mesh_el.find(vertices_tag)
    if vertices_el is None:
        raise RuntimeError("Mesh is missing <vertices>.")
    vertices: List[Tuple[float, float, float]] = []
    for v in vertices_el.findall(vertex_tag):
        try:
            x = float(v.get("x", "0"))
            y = float(v.get("y", "0"))
            z = float(v.get("z", "0"))
        except ValueError as exc:
            raise RuntimeError("Invalid vertex coordinate.") from exc
        vertices.append((x, y, z))

    triangles_el = mesh_el.find(triangles_tag)
    if triangles_el is None:
        raise RuntimeError("Mesh is missing <triangles>.")
    triangles: List[TriangleData] = []
    for t in triangles_el.findall(triangle_tag):
        try:
            v1 = int(t.attrib["v1"])
            v2 = int(t.attrib["v2"])
            v3 = int(t.attrib["v3"])
        except KeyError as exc:
            raise RuntimeError("Triangle is missing vertex indices.") from exc
        except ValueError as exc:
            raise RuntimeError("Triangle vertex indices must be integers.") from exc
        extra_attrs = {k: v for k, v in t.attrib.items() if k not in {"v1", "v2", "v3"}}
        triangles.append(TriangleData((v1, v2, v3), extra_attrs))

    if not vertices or not triangles:
        raise RuntimeError("Mesh does not contain any geometry.")
    return vertices, triangles


def triangle_area(tri_points: Sequence[Tuple[float, float, float]]) -> float:
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri_points
    ab = (bx - ax, by - ay, bz - az)
    ac = (cx - ax, cy - ay, cz - az)
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    return 0.5 * math.sqrt(cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2)


def points_close(p1: Tuple[float, float, float], p2: Tuple[float, float, float], tol: float = TOLERANCE) -> bool:
    return (
        abs(p1[0] - p2[0]) <= tol
        and abs(p1[1] - p2[1]) <= tol
        and abs(p1[2] - p2[2]) <= tol
    )


def dedupe_polygon(points: List[Tuple[float, float, float]]) -> List[Tuple[float, float, float]]:
    if not points:
        return []
    cleaned: List[Tuple[float, float, float]] = []
    for pt in points:
        if not cleaned or not points_close(cleaned[-1], pt):
            cleaned.append(pt)
    if len(cleaned) >= 2 and points_close(cleaned[0], cleaned[-1]):
        cleaned.pop()
    return cleaned


def quantize_point(point: Point3D, digits: int = POINT_ROUND_DIGITS) -> Point3D:
    return (round(point[0], digits), round(point[1], digits), round(point[2], digits))


def triangle_plane_segment(
    tri_points: Sequence[Point3D],
    plane_x: float,
) -> Optional[Tuple[Point3D, Point3D]]:
    distances = [pt[0] - plane_x for pt in tri_points]
    if all(abs(d) <= TOLERANCE for d in distances):
        return None

    def add_point(collection: List[Point3D], point: Point3D) -> None:
        for existing in collection:
            if points_close(existing, point):
                return
        collection.append(point)

    intersections: List[Point3D] = []
    for i in range(3):
        j = (i + 1) % 3
        pi = tri_points[i]
        pj = tri_points[j]
        di = distances[i]
        dj = distances[j]
        if abs(di) <= TOLERANCE and abs(dj) <= TOLERANCE:
            add_point(intersections, (plane_x, pi[1], pi[2]))
            add_point(intersections, (plane_x, pj[1], pj[2]))
            continue
        if abs(di) <= TOLERANCE:
            add_point(intersections, (plane_x, pi[1], pi[2]))
        if di * dj < 0:
            t = di / (di - dj)
            new_point = (
                pi[0] + t * (pj[0] - pi[0]),
                pi[1] + t * (pj[1] - pi[1]),
                pi[2] + t * (pj[2] - pi[2]),
            )
            add_point(intersections, (plane_x, new_point[1], new_point[2]))
        elif abs(dj) <= TOLERANCE:
            add_point(intersections, (plane_x, pj[1], pj[2]))

    if len(intersections) != 2:
        return None
    if points_close(intersections[0], intersections[1]):
        return None
    return intersections[0], intersections[1]


def build_loops_from_segments(segments: Sequence[SegmentData]) -> List[Tuple[List[Point3D], Dict[str, str]]]:
    if not segments:
        return []

    quant_segments = [
        (quantize_point(segment.start), quantize_point(segment.end))
        for segment in segments
    ]

    degenerate_segments = sum(1 for k1, k2 in quant_segments if k1 == k2)
    unique_segments: List[SegmentData] = []
    unique_quant: List[Tuple[Point3D, Point3D]] = []
    seen_keys: Set[Tuple[Point3D, Point3D]] = set()
    for segment, quant_pair in zip(segments, quant_segments):
        k1, k2 = quant_pair
        if k1 == k2:
            continue
        key = tuple(sorted((k1, k2)))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique_segments.append(segment)
        unique_quant.append(quant_pair)

    segments = unique_segments
    quant_segments = unique_quant

    adjacency: Dict[Point3D, List[int]] = {}
    for idx, (k1, k2) in enumerate(quant_segments):
        if k1 == k2:
            continue
        adjacency.setdefault(k1, []).append(idx)
        adjacency.setdefault(k2, []).append(idx)

    # Debug: Check connectivity
    odd_degree_vertices = [(v, len(edges)) for v, edges in adjacency.items() if len(edges) % 2 != 0]
    print(f"DEBUG: Degenerate segments: {degenerate_segments}")
    print(f"DEBUG: Vertices with odd degree: {len(odd_degree_vertices)}")
    print(f"DEBUG: Unique vertices: {len(adjacency)}")
    if odd_degree_vertices:
        print(f"DEBUG: Odd degree counts: {[degree for v, degree in odd_degree_vertices]}")

    loops: List[Tuple[List[Point3D], Dict[str, str]]] = []
    used_edges: Set[int] = set()
    failed_loops = 0
    for start_idx, segment in enumerate(segments):
        if start_idx in used_edges:
            continue
        k_start = quant_segments[start_idx][0]
        k_next = quant_segments[start_idx][1]
        if k_start == k_next:
            continue

        # Track edges used in THIS loop attempt
        temp_used: Set[int] = {start_idx}
        loop_points: List[Point3D] = [segment.start, segment.end]
        current_key = k_next
        guard = 0
        max_steps = len(segments) * 4

        while current_key != k_start and guard < max_steps:
            guard += 1
            next_edge: Optional[int] = None
            for edge_idx in adjacency.get(current_key, []):
                if edge_idx in used_edges or edge_idx in temp_used:
                    continue
                next_edge = edge_idx
                break
            if next_edge is None:
                # Loop failed - DON'T mark edges as used
                failed_loops += 1
                print(f"DEBUG: Loop failed - no continuation from vertex at step {guard}")
                break
            temp_used.add(next_edge)
            seg = segments[next_edge]
            a, b = seg.start, seg.end
            k_a, k_b = quant_segments[next_edge]
            if k_a == current_key:
                loop_points.append(b)
                current_key = k_b
            else:
                loop_points.append(a)
                current_key = k_a

        # Only mark edges as used if loop closed successfully
        if current_key == k_start:
            used_edges.update(temp_used)
            cleaned = dedupe_polygon(loop_points)
            if len(cleaned) >= 3:
                loops.append((cleaned, dict(segment.attrs)))
            else:
                print(f"DEBUG: Loop had only {len(cleaned)} points after cleaning")

    print(f"DEBUG: Failed to close {failed_loops} loops, succeeded: {len(loops)}")

    # If we have partial loops or no loops, try to extract whatever paths we can
    if not loops and segments:
        print(f"DEBUG: No closed loops found. Attempting to extract longest paths")
        print(f"DEBUG: Used edges: {len(used_edges)}, Total segments: {len(segments)}")
        # Try to build open paths - collect connected segments
        unused = set(range(len(segments))) - used_edges
        print(f"DEBUG: Unused segments: {len(unused)}")

        while unused:
            # Start a new path from any unused segment
            start_idx = min(unused)
            unused.remove(start_idx)

            path_points: List[Point3D] = [segments[start_idx].start, segments[start_idx].end]
            current_end = quantize_point(segments[start_idx].end)

            # Extend forward
            while True:
                next_seg = None
                for idx in list(unused):
                    seg_start = quantize_point(segments[idx].start)
                    seg_end = quantize_point(segments[idx].end)
                    if seg_start == current_end:
                        next_seg = idx
                        path_points.append(segments[idx].end)
                        current_end = seg_end
                        break
                    elif seg_end == current_end:
                        next_seg = idx
                        path_points.append(segments[idx].start)
                        current_end = seg_start
                        break

                if next_seg is None:
                    break
                unused.remove(next_seg)

            # If we have enough points, try to close it or use as-is
            if len(path_points) >= 3:
                cleaned = dedupe_polygon(path_points)
                if len(cleaned) >= 3:
                    loops.append((cleaned, segments[start_idx].attrs))
                    print(f"DEBUG: Extracted path with {len(cleaned)} points")

    return loops


def polygon_signed_area_yz(points: Sequence[Point3D]) -> float:
    area = 0.0
    n = len(points)
    for i in range(n):
        y1, z1 = points[i][1], points[i][2]
        y2, z2 = points[(i + 1) % n][1], points[(i + 1) % n][2]
        area += y1 * z2 - y2 * z1
    return 0.5 * area


def point_in_polygon_yz(point: Tuple[float, float], polygon: Sequence[Point3D]) -> bool:
    y, z = point
    inside = False
    n = len(polygon)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        yi, zi = polygon[i][1], polygon[i][2]
        yj, zj = polygon[j][1], polygon[j][2]
        intersects = ((zi > z) != (zj > z)) and (
            y < (yj - yi) * (z - zi) / ((zj - zi) if abs(zj - zi) > TOLERANCE else TOLERANCE) + yi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def orient_loop(points: Sequence[Point3D], target_sign: int) -> List[Point3D]:
    oriented = list(points)
    area = polygon_signed_area_yz(oriented)
    # Don't skip orientation for small areas - they still need correct winding
    if target_sign == 0:
        return oriented
    # If area is extremely small, we can't determine orientation reliably
    # but we should still try to orient it
    if abs(area) > AREA_TOLERANCE:
        if target_sign > 0 and area < 0:
            oriented.reverse()
        elif target_sign < 0 and area > 0:
            oriented.reverse()
    return oriented


def corner_cross_yz(a: Point3D, b: Point3D, c: Point3D) -> float:
    ba_y = a[1] - b[1]
    ba_z = a[2] - b[2]
    bc_y = c[1] - b[1]
    bc_z = c[2] - b[2]
    return ba_y * bc_z - ba_z * bc_y


def point_in_triangle_yz(point: Point3D, triangle: Sequence[Point3D]) -> bool:
    def area2(p1: Point3D, p2: Point3D, p3: Point3D) -> float:
        return (p2[1] - p1[1]) * (p3[2] - p1[2]) - (p2[2] - p1[2]) * (p3[1] - p1[1])

    a, b, c = triangle
    v1 = area2(a, b, point)
    v2 = area2(b, c, point)
    v3 = area2(c, a, point)
    has_neg = (v1 < -TOLERANCE) or (v2 < -TOLERANCE) or (v3 < -TOLERANCE)
    has_pos = (v1 > TOLERANCE) or (v2 > TOLERANCE) or (v3 > TOLERANCE)
    return not (has_neg and has_pos)


def ear_clip_triangulation(points: Sequence[Point3D]) -> List[Tuple[Point3D, Point3D, Point3D]]:
    n = len(points)
    if n < 3:
        return []
    area = polygon_signed_area_yz(points)
    if abs(area) <= AREA_TOLERANCE:
        return []
    orientation_sign = 1 if area > 0 else -1
    indices = list(range(n))
    triangles: List[Tuple[Point3D, Point3D, Point3D]] = []
    guard = 0
    while len(indices) >= 3 and guard < n * n:
        ear_found = False
        for idx in range(len(indices)):
            prev_idx = indices[(idx - 1) % len(indices)]
            curr_idx = indices[idx]
            next_idx = indices[(idx + 1) % len(indices)]
            a = points[prev_idx]
            b = points[curr_idx]
            c = points[next_idx]
            cross = corner_cross_yz(a, b, c)
            # Use a more lenient tolerance check for convexity
            if cross * orientation_sign < -AREA_TOLERANCE:
                continue
            if any(
                point_in_triangle_yz(points[other_idx], (a, b, c))
                for other_idx in indices
                if other_idx not in (prev_idx, curr_idx, next_idx)
            ):
                continue
            # Verify triangle has non-zero area before adding
            if triangle_area((a, b, c)) > AREA_TOLERANCE:
                triangles.append((a, b, c))
            del indices[idx]
            ear_found = True
            break
        guard += 1
        if not ear_found:
            # Fallback: fan triangulation from first vertex
            base = points[indices[0]]
            for i in range(1, len(indices) - 1):
                tri = (base, points[indices[i]], points[indices[i + 1]])
                if triangle_area(tri) > AREA_TOLERANCE:
                    triangles.append(tri)
            break
    return triangles


def centroid_yz(points: Sequence[Point3D]) -> Tuple[float, float]:
    if not points:
        return 0.0, 0.0
    y_sum = sum(pt[1] for pt in points)
    z_sum = sum(pt[2] for pt in points)
    n = float(len(points))
    return y_sum / n, z_sum / n


def triangulate_component(
    mesh_acc: MeshAccumulator,
    outer_loop: Sequence[Point3D],
    hole_loops: Sequence[Sequence[Point3D]],
    attrs: Dict[str, str],
    target_sign: int,
) -> None:
    oriented_outer = orient_loop(outer_loop, target_sign=1)
    oriented_holes = [orient_loop(list(loop), target_sign=-1) for loop in hole_loops]
    flat_coords: List[float] = []
    all_points: List[Point3D] = []

    def append_loop(points: Sequence[Point3D]) -> None:
        for pt in points:
            all_points.append(pt)
            flat_coords.extend([pt[1], pt[2]])

    append_loop(oriented_outer)
    hole_indices: List[int] = []
    for loop in oriented_holes:
        hole_indices.append(len(all_points))
        append_loop(loop)

    triangles = earcut_triangulate(flat_coords, hole_indices or None, 2)
    if not triangles:
        return
    for i in range(0, len(triangles), 3):
        tri = [
            all_points[triangles[i]],
            all_points[triangles[i + 1]],
            all_points[triangles[i + 2]],
        ]
        if target_sign < 0:
            tri[1], tri[2] = tri[2], tri[1]
        mesh_acc.add_triangle(tri, attrs)


def add_cap_triangles(
    mesh_acc: MeshAccumulator,
    loops: Sequence[Tuple[Sequence[Point3D], Dict[str, str]]],
    target_sign: int,
) -> None:
    if not loops:
        return

    loop_infos: List[Dict[str, object]] = []
    for loop_points, attrs in loops:
        if len(loop_points) < 3:
            continue
        area = polygon_signed_area_yz(loop_points)
        if abs(area) <= AREA_TOLERANCE:
            continue
        loop_infos.append(
            {
                "points": list(loop_points),
                "attrs": attrs,
                "area": area,
                "parent": None,
                "children": [],
            }
        )

    if not loop_infos:
        return

    order = sorted(range(len(loop_infos)), key=lambda idx: -abs(loop_infos[idx]["area"]))  # type: ignore[index]
    for idx in order:
        info = loop_infos[idx]
        cy, cz = centroid_yz(info["points"])  # type: ignore[arg-type]
        for candidate_idx in order:
            if candidate_idx == idx:
                continue
            candidate = loop_infos[candidate_idx]
            if abs(candidate["area"]) <= abs(info["area"]):  # type: ignore[index]
                continue
            if point_in_polygon_yz((cy, cz), candidate["points"]):  # type: ignore[arg-type]
                info["parent"] = candidate_idx
                candidate["children"].append(idx)
                break

    roots = [idx for idx, info in enumerate(loop_infos) if info["parent"] is None]

    def traverse(idx: int, depth: int) -> None:
        info = loop_infos[idx]
        if depth % 2 == 0:
            child_indices = info["children"]
            if child_indices:
                triangulate_component(
                    mesh_acc,
                    info["points"],
                    [loop_infos[c]["points"] for c in child_indices],
                    info["attrs"],
                    target_sign,
                )
            else:
                oriented = orient_loop(info["points"], target_sign)
                cap_tris = ear_clip_triangulation(oriented)
                for tri in cap_tris:
                    mesh_acc.add_triangle(tri, info["attrs"])
        for child in info["children"]:
            traverse(child, depth + 1)

    for root in roots:
        traverse(root, 0)


def clip_polygon(
    points: Sequence[Tuple[float, float, float]],
    plane_x: float,
    keep_left: bool,
    tol: float = TOLERANCE,
) -> List[Tuple[float, float, float]]:
    if not points:
        return []

    def is_inside(pt: Tuple[float, float, float]) -> bool:
        if keep_left:
            return pt[0] <= plane_x + tol
        return pt[0] >= plane_x - tol

    def intersection(
        p1: Tuple[float, float, float],
        p2: Tuple[float, float, float],
    ) -> Tuple[float, float, float]:
        x1, y1, z1 = p1
        x2, y2, z2 = p2
        dx = x2 - x1
        if abs(dx) < tol:
            # Edge is nearly parallel; fall back to midpoint on the plane.
            return (plane_x, (y1 + y2) * 0.5, (z1 + z2) * 0.5)
        t = (plane_x - x1) / dx
        t = min(max(t, 0.0), 1.0)
        # Force X coordinate to be exactly plane_x to match cap vertices
        return (plane_x, y1 + t * (y2 - y1), z1 + t * (z2 - z1))

    output: List[Tuple[float, float, float]] = []
    prev_point = points[-1]
    prev_inside = is_inside(prev_point)
    for current_point in points:
        current_inside = is_inside(current_point)
        if current_inside:
            if not prev_inside:
                output.append(intersection(prev_point, current_point))
            # Snap vertices that are very close to the plane to exact plane_x
            if abs(current_point[0] - plane_x) <= tol:
                output.append((plane_x, current_point[1], current_point[2]))
            else:
                output.append(current_point)
        elif prev_inside:
            output.append(intersection(prev_point, current_point))
        prev_point = current_point
        prev_inside = current_inside
    return output


def triangulate_polygon(
    polygon: Sequence[Tuple[float, float, float]],
    accumulator: MeshAccumulator,
    attrs: Dict[str, str],
) -> None:
    if len(polygon) < 3:
        return
    anchor = polygon[0]
    for idx in range(1, len(polygon) - 1):
        tri_points = (anchor, polygon[idx], polygon[idx + 1])
        if triangle_area(tri_points) <= AREA_TOLERANCE:
            continue
        accumulator.add_triangle(tri_points, attrs)


def split_mesh(
    vertices: Sequence[Tuple[float, float, float]],
    triangles: Sequence[TriangleData],
    plane_x: float,
) -> Tuple[MeshAccumulator, MeshAccumulator, List[Tuple[List[Point3D], Dict[str, str]]]]:
    left = MeshAccumulator()
    right = MeshAccumulator()

    # Deduplicate segments by keeping only unique edges
    # For watertight mesh: edges appear once = true boundary
    segment_map: Dict[Tuple[Point3D, Point3D], SegmentData] = {}

    triangles_intersecting = 0
    for tri in triangles:
        tri_points = [vertices[i] for i in tri.indices]
        segment = triangle_plane_segment(tri_points, plane_x)
        if segment:
            triangles_intersecting += 1
            # Use quantized points to ensure perfect matching in loop building
            p0 = quantize_point(segment[0])
            p1 = quantize_point(segment[1])

            # Normalize segment direction for deduplication
            if (p0[1], p0[2]) > (p1[1], p1[2]):
                p0, p1 = p1, p0

            key = (p0, p1)
            # Keep first occurrence only
            if key not in segment_map:
                segment_map[key] = SegmentData(p0, p1, dict(tri.attrs))

        for keep_left, acc in ((True, left), (False, right)):
            clipped = dedupe_polygon(clip_polygon(tri_points, plane_x, keep_left))
            if len(clipped) < 3:
                continue
            triangulate_polygon(clipped, acc, tri.attrs)

    segments = list(segment_map.values())

    print(f"DEBUG: Total triangles: {len(triangles)}, Intersecting plane: {triangles_intersecting}")
    print(f"DEBUG: Total segments after deduplication: {len(segments)}")
    print(f"DEBUG: Plane X coordinate: {plane_x}")
    print(f"DEBUG: Left mesh body triangles (before caps): {len(left.triangles)}")
    print(f"DEBUG: Right mesh body triangles (before caps): {len(right.triangles)}")

    # Check if body meshes have geometry at the bottom (for floor/first layer)
    if left.vertices:
        left_z_coords = [v[2] for v in left.vertices]
        left_z_min = min(left_z_coords)
        left_bottom_verts = sum(1 for z in left_z_coords if abs(z - left_z_min) < 0.5)
        print(f"DEBUG: Left mesh Z range: {left_z_min:.2f} to {max(left_z_coords):.2f}, bottom verts: {left_bottom_verts}")
    if right.vertices:
        right_z_coords = [v[2] for v in right.vertices]
        right_z_min = min(right_z_coords)
        right_bottom_verts = sum(1 for z in right_z_coords if abs(z - right_z_min) < 0.5)
        print(f"DEBUG: Right mesh Z range: {right_z_min:.2f} to {max(right_z_coords):.2f}, bottom verts: {right_bottom_verts}")

    loops = build_loops_from_segments(segments)
    return left, right, loops


def format_float(value: float) -> str:
    return f"{value:.15g}"


def write_mesh(mesh_el: ET.Element, mesh_data: MeshAccumulator, core_ns: str) -> None:
    if not mesh_data.has_geometry():
        raise RuntimeError("Attempted to write an empty mesh.")

    for child in list(mesh_el):
        mesh_el.remove(child)

    vertices_el = ET.SubElement(mesh_el, qname(core_ns, "vertices"))
    for x, y, z in mesh_data.vertices:
        vertex_el = ET.SubElement(vertices_el, qname(core_ns, "vertex"))
        vertex_el.set("x", format_float(x))
        vertex_el.set("y", format_float(y))
        vertex_el.set("z", format_float(z))

    triangles_el = ET.SubElement(mesh_el, qname(core_ns, "triangles"))
    for tri in mesh_data.triangles:
        triangle_el = ET.SubElement(triangles_el, qname(core_ns, "triangle"))
        triangle_el.set("v1", str(tri.indices[0]))
        triangle_el.set("v2", str(tri.indices[1]))
        triangle_el.set("v3", str(tri.indices[2]))
        for key, value in tri.attrs.items():
            triangle_el.set(key, value)


def load_model(path: Path) -> Tuple[ET.ElementTree, ET.Element, str, Dict[str, str]]:
    namespaces = capture_namespaces(path)
    register_namespaces(namespaces)
    tree = ET.parse(path)
    root = tree.getroot()
    core_ns = extract_namespace(root.tag)
    return tree, root, core_ns, namespaces


def get_resources(root: ET.Element, core_ns: str) -> ET.Element:
    resources = root.find(qname(core_ns, "resources"))
    if resources is None:
        raise RuntimeError("Model is missing <resources>.")
    return resources


def find_object(resources: ET.Element, core_ns: str, object_id: str) -> ET.Element:
    for obj in resources.findall(qname(core_ns, "object")):
        if obj.get("id") == object_id:
            return obj
    raise RuntimeError(f"Object id {object_id} not found in sub-model.")


def update_sub_model(
    tree: ET.ElementTree,
    root: ET.Element,
    core_ns: str,
    prod_ns: Optional[str],
    object_id: str,
) -> Optional[str]:
    resources = get_resources(root, core_ns)
    target_object = find_object(resources, core_ns, object_id)
    mesh_el = target_object.find(qname(core_ns, "mesh"))
    if mesh_el is None:
        raise RuntimeError(f"Object {object_id} does not contain a mesh.")

    original_object_copy = copy.deepcopy(target_object)
    vertices, triangles = read_mesh(mesh_el, core_ns)
    xs = [v[0] for v in vertices]
    x_min = min(xs)
    x_max = max(xs)
    x_split = 0.5 * (x_min + x_max)

    left_mesh, right_mesh, cap_loops = split_mesh(vertices, triangles, x_split)

    print(f"DEBUG: Found {len(cap_loops)} cap loop(s)")
    for i, (loop_points, _) in enumerate(cap_loops):
        print(f"  Loop {i}: {len(loop_points)} points")
        area = polygon_signed_area_yz(loop_points)
        print(f"    Signed area (YZ): {area}")

        # Analyze Z range of loop points
        z_coords = [pt[2] for pt in loop_points]
        print(f"    Z range: {min(z_coords):.3f} to {max(z_coords):.3f}")

        # Check if loop is mostly vertical or horizontal
        y_coords = [pt[1] for pt in loop_points]
        y_range = max(y_coords) - min(y_coords)
        z_range = max(z_coords) - min(z_coords)
        print(f"    Y extent: {y_range:.3f}, Z extent: {z_range:.3f}")

    # SKIP CAPPING - Export clean split without caps
    # The body mesh preserves the floor geometry from clipping operation
    # Meshes will have open edges at cut plane and require external repair
    print(f"DEBUG: Skipping cap generation (no-caps mode)")
    print(f"DEBUG: Meshes will have open edges at cut plane - use external repair tool")
    print(f"DEBUG: Recommended: Blender's 'Make Manifold' or online mesh repair")
    created_object_id: Optional[str] = None

    if not left_mesh.has_geometry() and not right_mesh.has_geometry():
        raise RuntimeError("Splitting removed all triangles; aborting.")

    if left_mesh.has_geometry() and right_mesh.has_geometry():
        write_mesh(mesh_el, left_mesh, core_ns)
        new_object = copy.deepcopy(original_object_copy)
        new_object_id = next_free_id(obj.get("id") for obj in resources.findall(qname(core_ns, "object")))
        new_object.set("id", new_object_id)
        new_mesh_el = new_object.find(qname(core_ns, "mesh"))
        if new_mesh_el is None:
            raise RuntimeError("New object template is missing a <mesh> element.")
        write_mesh(new_mesh_el, right_mesh, core_ns)
        assign_new_uuid(new_object, prod_ns)
        resources.append(new_object)
        created_object_id = new_object_id
    elif left_mesh.has_geometry():
        write_mesh(mesh_el, left_mesh, core_ns)
    else:
        write_mesh(mesh_el, right_mesh, core_ns)

    return created_object_id


def component_matches(
    component: ET.Element,
    normalized_sub_model: str,
    target_object_id: str,
) -> bool:
    if component.get("objectid") != target_object_id:
        return False
    path_value = component.attrib.get("path")
    if path_value is None:
        for key, value in component.attrib.items():
            if key.endswith("}path"):
                path_value = value
                break
    if not path_value:
        return False
    component_path = normalize_model_path(path_value)
    return component_path == normalized_sub_model


def duplicate_wrapper_object(
    wrapper: ET.Element,
    resources: ET.Element,
    core_ns: str,
    prod_ns: Optional[str],
    new_mesh_object_id: str,
    normalized_sub_model: str,
    target_object_id: str,
    existing_ids: set[str],
) -> Tuple[str, ET.Element]:
    wrapper_copy = copy.deepcopy(wrapper)
    new_id = next_free_id(existing_ids)
    wrapper_copy.set("id", new_id)
    assign_new_uuid(wrapper_copy, prod_ns)

    components_el = wrapper_copy.find(qname(core_ns, "components"))
    if components_el is None:
        raise RuntimeError("Wrapper object is missing <components>.")
    for component in components_el.findall(qname(core_ns, "component")):
        if component_matches(component, normalized_sub_model, target_object_id):
            component.set("objectid", new_mesh_object_id)
            assign_new_uuid(component, prod_ns)
    existing_ids.add(new_id)
    resources.append(wrapper_copy)
    return new_id, wrapper_copy


def update_build_items_for_split(
    root: ET.Element,
    core_ns: str,
    prod_ns: Optional[str],
    wrapper_id_map: Dict[str, Optional[str]],
) -> None:
    build_el = root.find(qname(core_ns, "build"))
    if build_el is None:
        raise RuntimeError("Top-level model is missing <build>.")
    original_items = list(build_el)
    build_el.clear()
    for item in original_items:
        obj_id = item.get("objectid")
        if obj_id not in wrapper_id_map:
            build_el.append(item)
            continue
        # Existing wrapper represents the left half.
        build_el.append(item)
        new_wrapper_id = wrapper_id_map[obj_id]
        if new_wrapper_id:
            new_item = copy.deepcopy(item)
            new_item.set("objectid", new_wrapper_id)
            assign_new_uuid(new_item, prod_ns)
            build_el.append(new_item)


def update_top_model(
    tree: ET.ElementTree,
    root: ET.Element,
    core_ns: str,
    prod_ns: Optional[str],
    normalized_sub_model: str,
    original_object_id: str,
    new_object_id: Optional[str],
) -> None:
    resources = get_resources(root, core_ns)
    component_tag = qname(core_ns, "component")
    components_tag = qname(core_ns, "components")
    wrappers = resources.findall(qname(core_ns, "object"))
    existing_ids: Set[str] = {obj.get("id") for obj in wrappers if obj.get("id")}

    wrapper_id_map: Dict[str, Optional[str]] = {}
    updated_wrappers = 0
    duplicated_wrappers = 0

    for wrapper in wrappers:
        wrapper_id = wrapper.get("id")
        if not wrapper_id:
            continue
        components_el = wrapper.find(components_tag)
        if components_el is None:
            continue
        matched = False
        for component in components_el.findall(component_tag):
            if component_matches(component, normalized_sub_model, original_object_id):
                matched = True
                component.set("objectid", original_object_id)
                assign_new_uuid(component, prod_ns)
        if not matched:
            continue
        wrapper_id_map.setdefault(wrapper_id, None)
        updated_wrappers += 1
        if new_object_id:
            new_wrapper_id, _ = duplicate_wrapper_object(
                wrapper,
                resources,
                core_ns,
                prod_ns,
                new_object_id,
                normalized_sub_model,
                original_object_id,
                existing_ids,
            )
            wrapper_id_map[wrapper_id] = new_wrapper_id
            duplicated_wrappers += 1

    if not wrapper_id_map:
        print(
            "DEBUG: No wrapper objects referenced the target component; top model left unchanged."
        )
        return

    update_build_items_for_split(root, core_ns, prod_ns, wrapper_id_map)
    print(
        "DEBUG: Updated "
        f"{updated_wrappers} wrapper(s); duplicated {duplicated_wrappers} wrapper(s)."
    )


def main() -> None:
    args = parse_args()
    top_model_path = Path(args.top_model)
    sub_model_path = Path(args.sub_model)
    normalized_sub_model = normalize_model_path(str(sub_model_path))
    for path in (top_model_path, sub_model_path):
        if not path.exists():
            raise SystemExit(f"File not found: {path}")

    # Split the object in the sub-model
    sub_tree, sub_root, sub_core_ns, sub_namespaces = load_model(sub_model_path)
    prod_ns = sub_namespaces.get("p")
    new_object_id = update_sub_model(sub_tree, sub_root, sub_core_ns, prod_ns, args.object_id)

    if not new_object_id:
        print(f"Split object {args.object_id}; mesh produced a single half.")
        sub_tree.write(sub_model_path, encoding="utf-8", xml_declaration=True)
        return

    # Update the top model with the split objects
    top_tree, top_root, top_core_ns, top_namespaces = load_model(top_model_path)
    prod_ns_top = top_namespaces.get("p")
    update_top_model(
        top_tree,
        top_root,
        top_core_ns,
        prod_ns_top,
        normalized_sub_model,
        args.object_id,
        new_object_id,
    )

    # Write both files
    sub_tree.write(sub_model_path, encoding="utf-8", xml_declaration=True)
    top_tree.write(top_model_path, encoding="utf-8", xml_declaration=True)

    print(f"Split object {args.object_id}; created new object {new_object_id}.")


if __name__ == "__main__":
    main()
