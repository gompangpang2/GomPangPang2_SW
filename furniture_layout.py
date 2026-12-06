"""Normalize the floor coordinates shared by the game and local preview."""
import json
import math
from pathlib import Path


def parse_placements(payload):
    if not isinstance(payload, dict) or not 1 <= len(payload) <= 10:
        raise ValueError("배치할 가구를 선택해 주세요.")
    placements = {}
    for item, position in payload.items():
        if not isinstance(position, dict):
            raise ValueError("가구 위치가 올바르지 않아요.")
        x, floor = position.get("x"), position.get("floor")
        height = {"art": (50, 78), "plant": (12, 68), "lamp": (12, 68)}.get(item, (12, 41))
        if not (_within(x, 7, 93) and _within(floor, *height)):
            raise ValueError("가구를 배치할 수 있는 위치를 선택해 주세요.")
        placements[item] = {"x": round(x, 2), "floor": round(floor, 2)}
    return placements


def _within(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


# These coordinates also drive the browser's room and furniture previews.
with (Path(__file__).resolve().parent / "templates/components/furniture_geometry.json").open() as geometry:
    FURNITURE = json.load(geometry)

OVERLAP_MESSAGE = "다른 가구와 겹치거나 받침이 없는 위치예요. 빈자리를 선택해 주세요."


def _scale(floor):
    return 1 + (30 - floor) * .024


def _surface(point, layout):
    for item, base in layout.items():
        shape = FURNITURE[item]
        if "top" not in shape:
            continue
        x, floor = base["x"], base["floor"]
        top = floor + _scale(floor) * shape["size"] * shape["top"]
        offset = shape["size"] * .09
        if abs(point["floor"] - top) < .02 and any(
            abs(point["x"] - max(7, min(93, x + side * offset))) < .02
            for side in (-1, 1)
        ):
            return item, floor
    return None


def validate_layout(owned, saved, updates):
    """Validate moved items against the final layout and the built-in wardrobe."""
    layout = {item: saved.get(item, FURNITURE[item]) for item in owned if item in FURNITURE}
    layout.update(updates)
    layout["wardrobe"] = FURNITURE["wardrobe"]
    props = {"plant", "lamp"}
    surfaces = {item: _surface(layout[item], layout) for item in props & layout.keys()}
    for item, surface in surfaces.items():
        if layout[item]["floor"] > 41 and not surface:
            old_surface = item in saved and _surface(saved[item], {**layout, **saved})
            if item in updates or (old_surface and old_surface[0] in updates):
                raise ValueError(OVERLAP_MESSAGE)

    for item, a in updates.items():
        for other, b in layout.items():
            if item == other or {"rug", "art"} & {item, other}:
                continue
            surface, other_surface = surfaces.get(item), surfaces.get(other)
            if surface or other_surface:
                if not surface or not other_surface or surface[0] != other_surface[0]:
                    continue
                width = (FURNITURE[item]["halfWidth"] + FURNITURE[other]["halfWidth"]) * _scale(surface[1])
                if abs(a["x"] - b["x"]) < width:
                    raise ValueError(OVERLAP_MESSAGE)
                continue
            dx = FURNITURE[item]["halfWidth"] * _scale(a["floor"]) + FURNITURE[other]["halfWidth"] * _scale(b["floor"])
            dy = FURNITURE[item]["halfDepth"] * _scale(a["floor"]) + FURNITURE[other]["halfDepth"] * _scale(b["floor"])
            if abs(a["x"] - b["x"]) < dx and abs(a["floor"] - b["floor"]) < dy:
                raise ValueError(OVERLAP_MESSAGE)



def default_position(item, owned, saved):
    """Keep the familiar starting point, then look for a nearby free spot."""
    preset = FURNITURE[item]
    preferred = {"x": preset["x"], "floor": preset["floor"]}
    if item in {"rug", "art"}:
        return preferred
    candidates = [{"x": x, "floor": floor} for x in range(10, 92, 3)
                  for floor in range(14, 42, 3) if floor <= 27 + min(x, 100 - x) * .56]
    candidates.sort(key=lambda point: (point["x"] - preferred["x"]) ** 2 +
                    (point["floor"] - preferred["floor"]) ** 2)
    for point in [preferred, *candidates]:
        try:
            validate_layout(owned, saved, {item: point})
        except ValueError:
            continue
        return point
    raise ValueError(OVERLAP_MESSAGE)
