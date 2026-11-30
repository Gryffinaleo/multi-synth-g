"""Camera sampling and placement: keeps gauges inside frame and non-overlapping.

Heterogeneous scenes contain a round dial, a rectangular meter and a long glass
thermometer, so containment and spacing are measured on each instance's 2D
footprint polygon instead of a dial circle. Per-type size targets keep every
gauge large enough to be labelled (and, later, read).
"""
from __future__ import annotations

import math
import os

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Quaternion, Vector

from gauge_dataset.synth import geometry
from gauge_dataset.synth.constants import DIAL_RADIUS
from gauge_dataset.synth.instances import instance_view_angle


def log(*args) -> None:
    print("[synth]", *args, flush=True)


def sample_view_angle(cfg: dict, rng) -> tuple[str, float]:
    dist = cfg["view_angle"]
    buckets = [name for name in ("frontal", "small", "medium", "large") if name in dist]
    weights = [float(dist[name]) for name in buckets]
    bucket = rng.choices(buckets, weights=weights, k=1)[0]
    if bucket == "frontal":
        return bucket, 0.0
    lo, hi = dist[f"{bucket}_range"]
    return bucket, rng.uniform(lo, hi)


def place_camera(cam, distance: float, view_angle: float, azimuth: float, roll: float, target: Vector) -> None:
    """Look at ``target`` with an explicit basis so the image is never rolled by azimuth."""
    v = math.radians(view_angle)
    a = math.radians(azimuth)
    direction = Vector((math.sin(v) * math.cos(a), math.sin(v) * math.sin(a), math.cos(v)))
    cam.location = target + direction * distance

    forward = (target - cam.location).normalized()
    z_axis = -forward
    world_up = Vector((0.0, 1.0, 0.0))
    x_axis = world_up.cross(z_axis)
    if x_axis.length < 1e-6:
        x_axis = Vector((1.0, 0.0, 0.0)).cross(z_axis)
    x_axis.normalize()
    y_axis = z_axis.cross(x_axis)
    basis = Matrix((x_axis, y_axis, z_axis)).transposed().to_4x4()
    quat = basis.to_quaternion() @ Quaternion((0.0, 0.0, 1.0), math.radians(roll))
    cam.rotation_euler = quat.to_euler()


def project_point(point, width: float, height: float) -> tuple[float, float]:
    cam = bpy.data.objects["Camera"]
    co = world_to_camera_view(bpy.context.scene, cam, Vector(point))
    return co.x * width, (1.0 - co.y) * height


def instance_homography(inst, width: float, height: float) -> np.ndarray:
    r = 0.9
    local = np.array([[-r, -r], [r, -r], [r, r], [-r, r]], dtype=float)
    world = inst.empty.matrix_world
    dst = []
    for x, y in local:
        p = world @ Vector((float(x), float(y), 0.0))
        dst.append(project_point(p, width, height))
    return geometry.solve_homography(local, np.asarray(dst, dtype=float))


def instance_footprint_px(inst, width: float, height: float) -> np.ndarray:
    points = []
    for local in inst.footprint_local():
        world = inst.empty.matrix_world @ Vector((float(local[0]), float(local[1]), float(local[2])))
        points.append(project_point(world, width, height))
    return np.asarray(points, dtype=float)


def instance_world_bounds(inst) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for local in inst.footprint_local():
        world = inst.empty.matrix_world @ Vector((float(local[0]), float(local[1]), float(local[2])))
        xs.append(world.x)
        ys.append(world.y)
    return min(xs), max(xs), min(ys), max(ys)


def measure_instances(instances: list, width: float, height: float) -> dict:
    metrics = []
    polys = []
    for inst in instances:
        poly = geometry.convex_hull(instance_footprint_px(inst, width, height))
        bbox = geometry.bbox_of(poly)
        kind = getattr(inst, "kind", "analog_pointer")
        if kind == "analog_pointer":
            homography = instance_homography(inst, width, height)
            circle = geometry.apply_homography(homography, geometry.circle_points(DIAL_RADIUS, 64))
            center = geometry.apply_homography(homography, [[0.0, 0.0]])[0]
            radius_px = geometry.mean_radius(center, circle)
        else:
            homography = None
            circle = None
            center = np.mean(poly, axis=0)
            radius_px = 0.0
        axis, size_m = inst.size_metric()
        if axis == "diameter":
            size_px = 2.0 * float(radius_px)
        elif axis == "height":
            size_px = bbox[3] - bbox[1]
        else:
            size_px = bbox[2] - bbox[0]
        reference = height if axis == "height" else width
        inside = geometry.points_inside(poly, width, height, margin=6.0)
        metrics.append(
            {
                "inst": inst,
                "H": homography,
                "circle": circle,
                "poly": poly,
                "center": center,
                "bbox": bbox,
                "radius_px": float(radius_px),
                "inside": inside,
                "size_px": float(size_px),
                "size_axis": axis,
                "size_m": float(size_m),
                "size_ratio": float(size_px / max(1.0, reference)),
            }
        )
        polys.append(poly)

    gaps = []
    for i in range(len(metrics)):
        for j in range(i + 1, len(metrics)):
            gaps.append(geometry.polygon_distance(polys[i], polys[j]))

    return {
        "metrics": metrics,
        "min_inside": min((m["inside"] for m in metrics), default=1.0),
        "min_gap": min(gaps) if gaps else math.inf,
    }


def _size_ok(cfg: dict, metric: dict) -> bool:
    targets = cfg.get("type_size_targets") or {}
    lo_hi = targets.get(metric["inst"].kind)
    if lo_hi is None:
        return True
    lo, hi = float(lo_hi[0]), float(lo_hi[1])
    min_px = float((cfg.get("type_min_px") or {}).get(metric["inst"].kind, 0.0))
    return lo <= metric["size_ratio"] <= hi and metric["size_px"] >= min_px


def scene_extent(instances: list) -> tuple[float, float]:
    """Return the half extents of the whole gauge group around its center."""
    if not instances:
        return 1.0, 1.0
    bounds = [instance_world_bounds(inst) for inst in instances]
    min_x = min(bound[0] for bound in bounds)
    max_x = max(bound[1] for bound in bounds)
    min_y = min(bound[2] for bound in bounds)
    max_y = max(bound[3] for bound in bounds)
    return (max_x - min_x) / 2.0, (max_y - min_y) / 2.0


def solve_camera(cfg: dict, instances: list, cam, rng, view_angle=None, bucket=None,
                 extent: tuple[float, float] | None = None, azimuth=None,
                 cam_roll=None, refine=False) -> dict | None:
    width, height = float(cfg["width"]), float(cfg["height"])
    if view_angle is None:
        bucket, view_angle = sample_view_angle(cfg, rng)
    azimuth = rng.uniform(0.0, 360.0) if azimuth is None else float(azimuth)
    cam_roll = rng.uniform(*cfg.get("camera_roll_deg", [-12.0, 12.0])) if cam_roll is None else float(cam_roll)
    min_gap = float(cfg.get("min_gauge_gap_px", 12.0))

    bounds = [instance_world_bounds(inst) for inst in instances]
    if bounds:
        min_x = min(bound[0] for bound in bounds)
        max_x = max(bound[1] for bound in bounds)
        min_y = min(bound[2] for bound in bounds)
        max_y = max(bound[3] for bound in bounds)
    else:
        min_x, max_x, min_y, max_y = -1.0, 1.0, -1.0, 1.0
    target = Vector(((min_x + max_x) / 2.0, (min_y + max_y) / 2.0, 0.0))
    if extent is None:
        half_w, half_h = (max_x - min_x) / 2.0, (max_y - min_y) / 2.0
    else:
        half_w, half_h = float(extent[0]), float(extent[1])
    f_px = (width / 2.0) / math.tan(float(cam.data.angle) / 2.0)
    margin = 14.0
    fit_scale = min((width / 2.0 - margin) / half_w, (height / 2.0 - margin) / half_h)
    distance = f_px / fit_scale if fit_scale > 1.0 else 40.0

    samples = []
    for factor in (0.62, 0.70, 0.78, 0.86, 0.94, 1.0, 1.08, 1.18, 1.3, 1.45):
        place_camera(cam, distance * factor, view_angle, azimuth, cam_roll, target)
        bpy.context.view_layer.update()
        info = measure_instances(instances, width, height)
        constraints_ok = (
            info["min_inside"] >= 0.999
            and info["min_gap"] >= min_gap
            and all(_size_ok(cfg, metric) for metric in info["metrics"])
        )
        max_instance_angle = max((instance_view_angle(inst) for inst in instances), default=0.0)
        instance_angle_limit = float(cfg.get("max_instance_view_angle", 50.0))
        for _ in range(8):
            if not (constraints_ok and max_instance_angle > instance_angle_limit and view_angle > 0.0):
                break
            view_angle = max(0.0, view_angle - (max_instance_angle - instance_angle_limit) - 0.1)
            place_camera(cam, distance * factor, view_angle, azimuth, cam_roll, target)
            bpy.context.view_layer.update()
            info = measure_instances(instances, width, height)
            constraints_ok = (
                info["min_inside"] >= 0.999
                and info["min_gap"] >= min_gap
                and all(_size_ok(cfg, metric) for metric in info["metrics"])
            )
            max_instance_angle = max((instance_view_angle(inst) for inst in instances), default=0.0)
        if constraints_ok and max_instance_angle <= instance_angle_limit:
            info["view_angle"] = view_angle
            info["bucket"] = bucket
            info["azimuth"] = azimuth
            info["roll"] = cam_roll
            info["distance"] = distance * factor
            return info
        samples.append(
            {
                "factor": factor,
                "view_angle": view_angle,
                "fit_ok": info["min_inside"] >= 0.999 and info["min_gap"] >= min_gap,
                "size_ok": all(_size_ok(cfg, metric) for metric in info["metrics"]),
                "angle_ok": max_instance_angle <= instance_angle_limit,
            }
        )
        if os.environ.get("SYNTH_DEBUG_CAM"):
            sizes = ",".join(
                f"{m['inst'].kind[:3]}:{m['size_ratio']:.2f}/{m['size_px']:.0f}"
                for m in info["metrics"]
            )
            log(
                f"  try n={len(instances)} f={factor:.2f} inside={info['min_inside']:.3f} "
                f"gap={info['min_gap']:.1f} {sizes}"
            )
    if not refine:
        return None
    for left, right in zip(samples, samples[1:]):
        if not (
            left["size_ok"]
            and not left["fit_ok"]
            and left["angle_ok"]
            and right["fit_ok"]
            and not right["size_ok"]
            and right["angle_ok"]
            and left["view_angle"] == right["view_angle"]
        ):
            continue
        refined_view_angle = left["view_angle"]
        for _ in range(16):
            factor = (left["factor"] + right["factor"]) / 2.0
            place_camera(cam, distance * factor, refined_view_angle, azimuth, cam_roll, target)
            bpy.context.view_layer.update()
            info = measure_instances(instances, width, height)
            fit_ok = info["min_inside"] >= 0.999 and info["min_gap"] >= min_gap
            size_ok = all(_size_ok(cfg, metric) for metric in info["metrics"])
            max_instance_angle = max((instance_view_angle(inst) for inst in instances), default=0.0)
            angle_ok = max_instance_angle <= instance_angle_limit
            if fit_ok and size_ok and angle_ok:
                info["view_angle"] = refined_view_angle
                info["bucket"] = bucket
                info["azimuth"] = azimuth
                info["roll"] = cam_roll
                info["distance"] = distance * factor
                return info
            sample = {
                "factor": factor,
                "fit_ok": fit_ok,
                "size_ok": size_ok,
                "angle_ok": angle_ok,
            }
            if size_ok and not fit_ok and angle_ok:
                left = sample
            elif fit_ok and not size_ok and angle_ok:
                right = sample
            else:
                break
    return None
