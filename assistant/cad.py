"""3D 설계: 도형을 조합한 설계도(JSON)를 실제 입체로 만들고 파일로 내보낸다.

설계도는 부품(part)의 목록이고, 각 부품은 도형 나무다. 단위는 mm, 위쪽이 Z축이다.
AI가 코드를 쓰는 대신 이 설계도만 쓰므로, 무엇이 만들어질지 예측할 수 있고 안전하다.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass

import numpy as np

MAX_DEPTH = 16
MAX_NODES = 600
MAX_SIZE = 10000.0
MAX_TRIANGLES = 600_000

GRAMMAR = """\
단위는 mm, Z축이 위쪽이다. 모든 기본 도형은 원점이 중심이다.
기본 도형:
- {"type":"box","size":[가로x,세로y,높이z],"radius":세로 모서리 둥글기(선택),"round_all":true면 모든 모서리를 둥글게(선택)}
- {"type":"cylinder","radius":r,"height":h,"radius_top":윗면 반지름(선택, 0이면 원뿔),"round":위아래 모서리 둥글기(선택)}  축은 Z
- {"type":"tube","radius":바깥 r,"inner_radius":안쪽 r,"height":h}  속이 빈 관
- {"type":"sphere","radius":r}
- {"type":"torus","major_radius":고리 반지름,"minor_radius":굵기 반지름}  고리가 XY 평면에 눕는다
- {"type":"prism","points":[[x,y],...],"height":h}  XY 평면의 다각형을 Z로 밀어 올린 기둥
- {"type":"revolve","points":[[r,z],...]}  단면(반지름 r, 높이 z)을 Z축 둘레로 돌린 회전체. 병, 그릇, 손잡이 꼭지에 쓴다
- {"type":"pipe","points":[[x,y,z],...],"radius":r,"smooth":true}  점들을 차례로 잇는 둥근 막대. 손잡이, 다리, 전선, 테두리처럼 휘어진 것에 쓴다. 점 사이는 부드러운 곡선으로 이어진다("smooth":false면 꺾인 직선)
조합:
- {"type":"union","children":[...]}  합치기
- {"type":"difference","children":[몸통, 깎을 것, ...]}  첫 도형에서 나머지를 깎아 낸다 (구멍, 홈, 속 비우기)
- {"type":"intersection","children":[...]}  겹치는 부분만
- {"type":"hull","children":[...]}  도형들을 감싸는 볼록한 덩어리 (매끈하게 이어진 모양)
- {"type":"repeat","child":도형,"count":개수,"step":[dx,dy,dz]}  같은 도형을 일정한 간격으로 늘어놓는다 (버튼 줄, 통풍 홈)
- {"type":"repeat","child":도형,"count":개수,"around_z":전체 각도(보통 360)}  Z축 둘레로 돌려 가며 늘어놓는다 (스피커 구멍, 바퀴살, 톱니)
모든 도형에 붙일 수 있는 변형(적용 순서: scale, rotate, move):
- "scale":[x,y,z] 배율, "rotate":[x축,y축,z축] 각도(도), "move":[x,y,z] 이동
부품에는 "material"로 재질을 정할 수 있다: "plastic"(유광 플라스틱, 기본), "matte"(무광), "metal"(금속), "rubber"(고무), "glass"(투명)."""

MATERIALS = ("plastic", "matte", "metal", "rubber", "glass")


class DesignError(ValueError):
    """설계도가 잘못됐을 때. 어디가 왜 틀렸는지 담아, AI가 고쳐서 다시 낼 수 있게 한다."""


@dataclass
class Part:
    name: str
    color: str
    solid: object  # manifold3d.Manifold
    material: str = "plastic"


class _Builder:
    def __init__(self):
        import manifold3d

        self.m = manifold3d
        self.nodes = 0
        self.copies = 1  # repeat 안에 있는 도형은 되풀이되는 수만큼 센다

    @staticmethod
    def curve(points: list[list[float]], steps: int) -> list[list[float]]:
        """점들을 모두 지나는 부드러운 곡선(캣멀-롬)을 따라 점을 더 촘촘히 찍는다."""
        p = np.array([points[0], *points, points[-1]], dtype=float)
        out = []
        for i in range(1, len(p) - 2):
            for k in range(steps):
                t = k / steps
                out.append(
                    0.5 * (2 * p[i] + (p[i + 1] - p[i - 1]) * t
                           + (2 * p[i - 1] - 5 * p[i] + 4 * p[i + 1] - p[i + 2]) * t * t
                           + (3 * p[i] - p[i - 1] - 3 * p[i + 1] + p[i + 2]) * t ** 3)
                )
        out.append(p[-2])
        return [[float(v) for v in point] for point in out]

    @staticmethod
    def segments(radius: float, most: int = 96) -> int:
        """반지름에 맞춰 원을 몇 조각으로 나눌지 정한다. 큰 원일수록 잘게 나눠 윤곽이 각져 보이지 않게 한다."""
        return max(20, min(most, int(2 * math.pi * abs(radius) / 1.0) // 4 * 4))

    # ---- 값 검사 --------------------------------------------------------

    def number(self, node: dict, key: str, where: str, default=None, minimum: float = 0.0, allow_zero=False) -> float:
        value = node.get(key, default)
        if value is None:
            raise DesignError(f"{where}: '{key}' 값이 필요합니다.")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise DesignError(f"{where}: '{key}'는 숫자여야 합니다.")
        too_small = value < minimum if allow_zero else value <= minimum
        if too_small or abs(value) > MAX_SIZE:
            raise DesignError(f"{where}: '{key}'는 {minimum}보다 크고 {MAX_SIZE:g} 이하여야 합니다 (받은 값 {value}).")
        return float(value)

    def vector(self, value, count: int, where: str, key: str) -> list[float]:
        ok = (
            isinstance(value, (list, tuple))
            and len(value) == count
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)
        )
        if not ok:
            raise DesignError(f"{where}: '{key}'는 숫자 {count}개의 목록이어야 합니다.")
        if any(abs(v) > MAX_SIZE for v in value):
            raise DesignError(f"{where}: '{key}' 값이 너무 큽니다.")
        return [float(v) for v in value]

    def polygon(self, node: dict, where: str):
        points = node.get("points")
        if not isinstance(points, list) or len(points) < 3:
            raise DesignError(f"{where}: 'points'는 점 3개 이상의 목록이어야 합니다.")
        clean = [self.vector(p, 2, where, "points의 각 점") for p in points]
        section = self.m.CrossSection([clean])
        if section.is_empty() or section.area() <= 0:
            raise DesignError(f"{where}: 'points'가 넓이가 있는 다각형을 이루지 못합니다.")
        return section

    # ---- 도형 만들기 ----------------------------------------------------

    def build(self, node, where: str, depth: int = 0):
        m = self.m
        self.nodes += self.copies
        if self.nodes > MAX_NODES:
            raise DesignError(f"도형이 너무 많습니다 (최대 {MAX_NODES}개). 더 단순하게 설계하세요.")
        if depth > MAX_DEPTH:
            raise DesignError(f"{where}: 도형이 너무 깊게 겹쳐 있습니다.")
        if isinstance(node, str):  # 도형을 글로 감싸 보내는 AI도 있다.
            try:
                node = json.loads(node)
            except json.JSONDecodeError:
                pass
        if not isinstance(node, dict):
            raise DesignError(f"{where}: 도형은 {{\"type\": ...}} 꼴의 객체여야 합니다.")
        kind = node.get("type")

        if kind == "box":
            x, y, z = self.vector(node.get("size"), 3, where, "size")
            if min(x, y, z) <= 0:
                raise DesignError(f"{where}: 'size'의 값은 모두 0보다 커야 합니다.")
            radius = self.number(node, "radius", where, default=0.0, allow_zero=True)
            if radius > 0:
                limit = (min(x, y, z) if node.get("round_all") else min(x, y)) / 2
                radius = min(radius, limit * 0.999)
            if radius > 0 and node.get("round_all"):
                corners = [
                    m.Manifold.sphere(radius, self.segments(radius, 32)).translate([sx * (x / 2 - radius), sy * (y / 2 - radius), sz * (z / 2 - radius)])
                    for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
                ]
                solid = m.Manifold.batch_hull(corners)
            elif radius > 0:
                inner = m.CrossSection.square([x - 2 * radius, y - 2 * radius], True)
                outline = inner.offset(radius, m.JoinType.Round, 2.0, self.segments(radius))
                solid = m.Manifold.extrude(outline, z).translate([0, 0, -z / 2])
            else:
                solid = m.Manifold.cube([x, y, z], True)

        elif kind == "cylinder":
            radius = self.number(node, "radius", where)
            height = self.number(node, "height", where)
            top = self.number(node, "radius_top", where, default=radius, allow_zero=True)
            fillet = min(self.number(node, "round", where, default=0.0, allow_zero=True), radius * 0.999, height / 2 * 0.999)
            if fillet > 0 and top == radius:
                # 모서리를 둥글린 단면을 돌려서 만든다.
                steps = [math.radians(a) for a in range(0, 91, 15)]
                profile = [[0.0, 0.0]]
                profile += [[radius - fillet + fillet * math.sin(a), fillet - fillet * math.cos(a)] for a in steps]
                profile += [[radius - fillet + fillet * math.cos(a), height - fillet + fillet * math.sin(a)] for a in steps]
                profile.append([0.0, height])
                solid = m.Manifold.revolve(m.CrossSection([profile]), self.segments(radius)).translate([0, 0, -height / 2])
            else:
                solid = m.Manifold.cylinder(height, radius, top, self.segments(max(radius, top)), True)

        elif kind == "tube":
            radius = self.number(node, "radius", where)
            inner = self.number(node, "inner_radius", where)
            height = self.number(node, "height", where)
            if inner >= radius:
                raise DesignError(f"{where}: 'inner_radius'는 'radius'보다 작아야 합니다.")
            count = self.segments(radius)
            solid = m.Manifold.cylinder(height, radius, radius, count, True) - m.Manifold.cylinder(
                height + 2, inner, inner, count, True
            )

        elif kind == "sphere":
            radius = self.number(node, "radius", where)
            solid = m.Manifold.sphere(radius, self.segments(radius, 64))

        elif kind == "torus":
            major = self.number(node, "major_radius", where)
            minor = self.number(node, "minor_radius", where)
            if minor >= major:
                raise DesignError(f"{where}: 'minor_radius'는 'major_radius'보다 작아야 합니다.")
            solid = m.Manifold.revolve(m.CrossSection.circle(minor, self.segments(minor, 32)).translate([major, 0]), self.segments(major + minor))

        elif kind == "prism":
            height = self.number(node, "height", where)
            solid = m.Manifold.extrude(self.polygon(node, where), height).translate([0, 0, -height / 2])

        elif kind == "revolve":
            points = node.get("points")
            if isinstance(points, list) and any(isinstance(p, list) and p and p[0] < 0 for p in points):
                raise DesignError(f"{where}: 회전체 단면의 반지름(각 점의 첫 값)은 0 이상이어야 합니다.")
            section = self.polygon(node, where)
            solid = m.Manifold.revolve(section, self.segments(section.bounds()[2]))

        elif kind == "pipe":
            radius = self.number(node, "radius", where)
            points = node.get("points")
            if not isinstance(points, list) or not 2 <= len(points) <= 60:
                raise DesignError(f"{where}: 'points'는 점 2개 이상 60개 이하의 목록이어야 합니다.")
            centers = [self.vector(p, 3, where, "points의 각 점") for p in points]
            if node.get("smooth", True) and len(centers) > 2:
                centers = self.curve(centers, max(2, min(6, 150 // len(centers))))
            ball = m.Manifold.sphere(radius, self.segments(radius, 24))
            balls = [ball.translate(c) for c in centers]
            # 이웃한 두 공을 감싼 덩어리를 차례로 이어 붙이면 둥근 막대가 된다.
            links = [m.Manifold.batch_hull([a, b]) for a, b in zip(balls, balls[1:])]
            solid = m.Manifold.batch_boolean(links, m.OpType.Add)

        elif kind == "repeat":
            count = node.get("count")
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 200:
                raise DesignError(f"{where}: 'count'는 1에서 200 사이의 정수여야 합니다.")
            if ("step" in node) == ("around_z" in node):
                raise DesignError(f"{where}: 'repeat'에는 'step'과 'around_z' 가운데 하나만 넣어야 합니다.")
            outer = self.copies
            self.copies = outer * count
            child = self.build(node.get("child"), f"{where}.child", depth + 1)
            self.copies = outer
            if "step" in node:
                step = self.vector(node["step"], 3, where, "step")
                copies = [child.translate([v * i for v in step]) for i in range(count)]
            else:
                total = self.number(node, "around_z", where, minimum=-MAX_SIZE)
                # 한 바퀴를 다 돌 때는 마지막이 처음과 겹치지 않게 나눈다.
                divisions = count if abs(total) >= 360 else max(count - 1, 1)
                copies = [child.rotate([0, 0, total * i / divisions]) for i in range(count)]
            solid = m.Manifold.batch_boolean(copies, m.OpType.Add)
        elif kind in ("union", "difference", "intersection", "hull"):
            children = node.get("children")
            if not isinstance(children, list) or not children:
                raise DesignError(f"{where}: '{kind}'에는 'children' 목록이 필요합니다.")
            solids = [self.build(child, f"{where}.children[{i}]", depth + 1) for i, child in enumerate(children)]
            if kind == "hull":
                solid = m.Manifold.batch_hull(solids)
            else:
                solid = solids[0]
                for other in solids[1:]:
                    if kind == "union":
                        solid = solid + other
                    elif kind == "difference":
                        solid = solid - other
                    else:
                        solid = solid ^ other
        else:
            raise DesignError(
                f"{where}: 알 수 없는 도형 '{kind}'. 쓸 수 있는 것: box, cylinder, tube, sphere, torus, prism, "
                "revolve, pipe, union, difference, intersection, hull, repeat"
            )

        if "scale" in node:
            scale = self.vector(node["scale"], 3, where, "scale")
            if any(v == 0 for v in scale):
                raise DesignError(f"{where}: 'scale'에 0은 쓸 수 없습니다.")
            solid = solid.scale(scale)
        if "rotate" in node:
            solid = solid.rotate(self.vector(node["rotate"], 3, where, "rotate"))
        if "move" in node:
            solid = solid.translate(self.vector(node["move"], 3, where, "move"))
        return solid


PALETTE = ["#35e0ff", "#ffb347", "#7dffb0", "#ff7d9c", "#b69cff", "#fff27d"]


def build_parts(parts) -> list[Part]:
    """설계도의 부품들을 입체로 만든다. 잘못된 곳이 있으면 DesignError."""
    if not isinstance(parts, list) or not parts:
        raise DesignError("parts는 부품이 하나 이상 든 목록이어야 합니다.")
    builder = _Builder()
    built = []
    for i, part in enumerate(parts):
        where = f"parts[{i}]"
        if not isinstance(part, dict) or "shape" not in part:
            raise DesignError(f"{where}: 부품에는 'name'과 'shape'가 필요합니다.")
        name = str(part.get("name") or f"부품{i + 1}")
        color = part.get("color")
        if not (isinstance(color, str) and len(color) == 7 and color.startswith("#")):
            color = PALETTE[i % len(PALETTE)]
        try:
            solid = builder.build(part["shape"], f"{where}.shape")
        except DesignError:
            raise
        except Exception as exc:  # 도형 라이브러리가 낸 오류도 AI가 읽을 수 있는 말로 바꾼다.
            raise DesignError(f"{where}({name})를 만들지 못했습니다: {exc}") from exc
        if solid.is_empty():
            raise DesignError(f"{where}({name}): 결과가 빈 도형입니다. 깎아 내는 도형이 몸통을 전부 없앴는지 확인하세요.")
        material = part.get("material") if part.get("material") in MATERIALS else "plastic"
        built.append(Part(name, color, solid, material))
    triangles = sum(p.solid.num_tri() for p in built)
    if triangles > MAX_TRIANGLES:
        raise DesignError(f"모델이 너무 복잡합니다 (삼각형 {triangles}개). 구나 둥근 모서리를 줄이세요.")
    return built


def bounds(solid) -> tuple[list[float], list[float]]:
    box = solid.bounding_box()
    return [float(v) for v in box[:3]], [float(v) for v in box[3:]]


def summarize(parts: list[Part]) -> dict:
    """전체 크기와 부품별 크기·부피. AI가 결과를 확인하고, 사용자에게 말해 줄 때 쓴다."""
    lows, highs, items = [], [], []
    for part in parts:
        low, high = bounds(part.solid)
        lows.append(low)
        highs.append(high)
        items.append(
            {
                "name": part.name,
                "size_mm": [round(h - lo, 1) for lo, h in zip(low, high)],
                "center_mm": [round((h + lo) / 2, 1) for lo, h in zip(low, high)],
                "volume_cm3": round(part.solid.volume() / 1000, 2),
            }
        )
    low = np.min(lows, axis=0)
    high = np.max(highs, axis=0)
    return {
        "size_mm": [round(float(v), 1) for v in high - low],
        "lowest_z_mm": round(float(low[2]), 1),
        "volume_cm3": round(sum(p.solid.volume() for p in parts) / 1000, 1),
        "parts": items,
    }


def mesh_arrays(solid) -> tuple[np.ndarray, np.ndarray]:
    mesh = solid.to_mesh()
    return np.asarray(mesh.vert_properties, dtype=np.float32)[:, :3], np.asarray(mesh.tri_verts, dtype=np.uint32)


def sharp_edges(vertices: np.ndarray, triangles: np.ndarray, degrees: float = 25.0) -> np.ndarray:
    """면이 꺾이는 모서리만 골라 선분 끝점들의 꼭짓점 번호(n, 2)로 돌려준다. 윤곽선을 그릴 때 쓴다."""
    corners = vertices[triangles]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)
    edges = np.sort(triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64), axis=1)
    faces = np.repeat(np.arange(len(triangles)), 3)
    keys = edges[:, 0] * (len(vertices) + 1) + edges[:, 1]
    order = np.argsort(keys, kind="stable")
    keys, edges, faces = keys[order], edges[order], faces[order]
    # 닫힌 입체에서는 모서리마다 면이 정확히 둘 붙는다. 정렬하면 그 둘이 나란히 놓인다.
    first = np.flatnonzero(keys[:-1] == keys[1:])
    bend = np.einsum("ij,ij->i", normals[faces[first]], normals[faces[first + 1]])
    return edges[first[bend < math.cos(math.radians(degrees))]]


def viewer_data(parts: list[Part]) -> dict:
    """화면에 그릴 때 쓰는 자료. 부품마다 색이 다르다."""
    out = []
    for part in parts:
        vertices, triangles = mesh_arrays(part.solid)
        low, high = bounds(part.solid)
        out.append(
            {
                "name": part.name,
                "color": part.color,
                "material": part.material,
                "size_mm": [round(h - lo, 1) for lo, h in zip(low, high)],
                "positions": np.round(vertices, 3).ravel().tolist(),
                "indices": triangles.ravel().tolist(),
                "edges": sharp_edges(vertices, triangles).ravel().tolist(),
            }
        )
    return {"parts": out}


def union_all(parts: list[Part]):
    solid = parts[0].solid
    for part in parts[1:]:
        solid = solid + part.solid
    return solid


def stl_bytes(parts: list[Part]) -> bytes:
    """3D 프린터용 STL(이진). 부품을 하나로 합쳐 겹친 곳이 속에 남지 않게 한다."""
    vertices, triangles = mesh_arrays(union_all(parts))
    corners = vertices[triangles]  # (n, 3, 3)
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)
    record = np.dtype([("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("attribute", "<u2")])
    data = np.zeros(len(triangles), dtype=record)
    data["normal"] = normals
    data["points"] = corners
    header = b"Luon 3D design (mm)".ljust(80, b" ")
    return header + struct.pack("<I", len(triangles)) + data.tobytes()


def obj_text(parts: list[Part]) -> str:
    """다른 3D 프로그램(블렌더 등)에서 이어서 편집할 수 있는 OBJ. 부품이 따로 나뉘어 들어간다."""
    lines = ["# Luon 3D design, units: mm"]
    offset = 1
    for i, part in enumerate(parts):
        vertices, triangles = mesh_arrays(part.solid)
        lines.append(f"o part{i + 1}")
        lines.extend(f"v {x:.4f} {y:.4f} {z:.4f}" for x, y, z in vertices.tolist())
        lines.extend(f"f {a + offset} {b + offset} {c + offset}" for a, b, c in triangles.tolist())
        offset += len(vertices)
    return "\n".join(lines) + "\n"
