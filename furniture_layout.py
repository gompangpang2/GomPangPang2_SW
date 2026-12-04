"""Normalize the floor coordinates shared by the game and local preview."""
import math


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
