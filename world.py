import pygame
import json
import os
import math
import subprocess
import re
import xml.etree.ElementTree as ET

from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict, Any


# ============================================================
# @toothymoth - Изометрическая карта PNZ-city
# ============================================================

THEME = {
    "bg": (16, 18, 24),
    "ground": (34, 38, 52),
    "grid": (72, 78, 102),
    "panel": (26, 29, 38),
    "panel_border": (60, 66, 84),
    "button": (45, 50, 66),
    "button_hover": (64, 72, 96),
    "button_active": (78, 112, 176),
    "text": (228, 230, 236),
    "text_dim": (160, 166, 180),
    "accent": (110, 146, 255),
    "select": (255, 214, 90),
    "danger": (224, 92, 92),
    "ok": (96, 205, 120),
    "bad": (235, 80, 80),
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}


def clamp(v, min_v, max_v):
    return max(min_v, min(max_v, v))


def relpath_safe(path: str) -> str:
    try:
        return os.path.relpath(path)
    except Exception:
        return path


def sanitize_id(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "asset"


def color_from_string(s: str) -> Tuple[int, int, int]:
    palette = [
        (231, 111, 81),
        (106, 176, 76),
        (72, 149, 239),
        (247, 197, 88),
        (181, 101, 255),
        (84, 207, 173),
        (255, 121, 198),
        (148, 190, 72),
    ]
    if not s:
        return palette[0]
    return palette[sum(ord(c) for c in s) % len(palette)]


def fit_surface(src: pygame.Surface, max_w: int, max_h: int) -> pygame.Surface:
    w, h = src.get_size()
    if w <= 0 or h <= 0:
        return src
    scale = min(max_w / w, max_h / h)
    if scale <= 0:
        return src
    nw = max(1, int(w * scale))
    nh = max(1, int(h * scale))
    return pygame.transform.smoothscale(src, (nw, nh))


def draw_panel(surface: pygame.Surface, rect: pygame.Rect, radius: int = 10):
    pygame.draw.rect(surface, THEME["panel"], rect, border_radius=radius)
    pygame.draw.rect(surface, THEME["panel_border"], rect, 1, border_radius=radius)


def draw_button(
    surface: pygame.Surface,
    rect: pygame.Rect,
    label: str,
    font: pygame.font.Font,
    hover: bool = False,
    active: bool = False,
):
    bg = THEME["button"]
    if active:
        bg = THEME["button_active"]
    elif hover:
        bg = THEME["button_hover"]

    pygame.draw.rect(surface, bg, rect, border_radius=7)
    pygame.draw.rect(surface, THEME["panel_border"], rect, 1, border_radius=7)

    text = font.render(label, True, THEME["text"])
    surface.blit(text, text.get_rect(center=rect.center))


def draw_tooltip(surface: pygame.Surface, lines: List[str], pos: Tuple[int, int], font: pygame.font.Font):
    if not lines:
        return

    surfs = [font.render(line, True, THEME["text"]) for line in lines]
    w = max(s.get_width() for s in surfs) + 18
    h = sum(s.get_height() for s in surfs) + 12

    x, y = pos
    x += 16
    y += 18

    rect = pygame.Rect(x, y, w, h)
    screen_rect = surface.get_rect()

    if rect.right > screen_rect.right - 6:
        rect.right = screen_rect.right - 6
    if rect.bottom > screen_rect.bottom - 6:
        rect.bottom = screen_rect.bottom - 6

    draw_panel(surface, rect, radius=8)

    yy = rect.top + 7
    for s in surfs:
        surface.blit(s, (rect.left + 9, yy))
        yy += s.get_height() + 2


# ============================================================
# CORE GEOMETRY / VIEW
# ============================================================

@dataclass
class Point3D:
    x: float
    y: float
    z: float

    def __add__(self, other):
        return Point3D(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other):
        return Point3D(self.x - other.x, self.y - other.y, self.z - other.z)

    def clone(self):
        return Point3D(self.x, self.y, self.z)


class WorldView:
    def __init__(self, width: int, height: int, cell_w: int = 64, cell_h: int = 32):
        self.width = width
        self.height = height
        self.cell_w = cell_w
        self.cell_h = cell_h
        self.camera_x = 0
        self.camera_y = 0
        self.scale = 1.0

    def world_to_screen(self, wx: float, wy: float, wz: float = 0) -> Tuple[float, float]:
        sx = (wx - wy) * (self.cell_w / 2) + self.width / 2 - self.camera_x
        sy = (wx + wy) * (self.cell_h / 2) + self.height / 2 - self.camera_y - wz * self.cell_h
        return sx * self.scale, sy * self.scale

    def screen_to_world(self, sx: float, sy: float) -> Point3D:
        sx_adj = sx / self.scale - (self.width / 2 - self.camera_x)
        sy_adj = sy / self.scale - (self.height / 2 - self.camera_y)
        wx = (sx_adj / (self.cell_w / 2) + sy_adj / (self.cell_h / 2)) / 2
        wy = (sy_adj / (self.cell_h / 2) - sx_adj / (self.cell_w / 2)) / 2
        return Point3D(wx, wy, 0)

    def move_camera(self, dx: float, dy: float):
        self.camera_x += dx
        self.camera_y += dy


# ============================================================
# WORLD OBJECTS
# ============================================================

class WorldObject:
    def __init__(self, object_id: str = None, layer: str = "ground"):
        self.object_id = object_id or str(id(self))
        self.layer = layer
        self.type_id = "object"

        self.wx = 0.0
        self.wy = 0.0
        self.wz = 0.0

        self.width = 1.0
        self.length = 1.0
        self.height = 1.0

        self.visible = True
        self.direction = 0
        self.size = 1.0
        self.base_scale = 1.0

        self.furniture_color = None
        self.world = None

        self.image = None
        self.image_path = None

        self.selectable = True
        self.solid = True

    def set_world(self, world):
        self.world = world

    @property
    def footprint_size(self) -> Tuple[float, float]:
        """
        Логический footprint на сетке.
        Если предмет повёрнут на 90°, ширина/длина меняются местами.
        """
        fw = self.width * self.size
        fl = self.length * self.size

        # 2 и 6 условно считаем поворотом на 90°
        if self.direction in (2, 6):
            fw, fl = fl, fw

        return fw, fl

    def center_world(self) -> Tuple[float, float, float]:
        fw, fl = self.footprint_size
        return self.wx + fw / 2, self.wy + fl / 2, self.wz

    def occupied_cells_at(self, x: float, y: float) -> List[Tuple[int, int]]:
        fw, fl = self.footprint_size
        if fw <= 0 or fl <= 0:
            return []

        x0 = int(math.floor(x + 1e-6))
        y0 = int(math.floor(y + 1e-6))
        x1 = int(math.ceil(x + fw - 1e-6))
        y1 = int(math.ceil(y + fl - 1e-6))

        cells = []
        for cx in range(x0, max(x0, x1)):
            for cy in range(y0, max(y0, y1)):
                cells.append((cx, cy))

        return cells

    def footprint_points(self, view: WorldView, x: Optional[float] = None, y: Optional[float] = None):
        if x is None:
            x = self.wx
        if y is None:
            y = self.wy

        fw, fl = self.footprint_size

        return [
            view.world_to_screen(x, y, self.wz),
            view.world_to_screen(x + fw, y, self.wz),
            view.world_to_screen(x + fw, y + fl, self.wz),
            view.world_to_screen(x, y + fl, self.wz),
        ]

    @property
    def sort_depth(self) -> float:
        if self.world and self.world.view:
            cx, cy, cz = self.center_world()
            _, sy = self.world.view.world_to_screen(cx, cy, cz)
            return sy
        return 0

    def render(self, surface: pygame.Surface, view: WorldView):
        if not self.visible:
            return

        pts = self.footprint_points(view)
        pygame.draw.polygon(surface, self.furniture_color or (200, 100, 100), pts)
        pygame.draw.polygon(surface, (18, 18, 24), pts, 1)

    def to_dict(self) -> dict:
        return {
            "class": self.__class__.__name__,
            "object_id": self.object_id,
            "type_id": getattr(self, "type_id", "unknown"),
            "layer": self.layer,
            "wx": self.wx,
            "wy": self.wy,
            "wz": self.wz,
            "width": self.width,
            "length": self.length,
            "height": self.height,
            "direction": self.direction,
            "size": self.size,
            "furniture_color": self.furniture_color,
            "image_path": getattr(self, "image_path", None),
        }

    def from_dict(self, data: dict):
        for key, val in data.items():
            if hasattr(self, key) and key not in ("image", "class"):
                setattr(self, key, val)


class FurnitureObject(WorldObject):
    def __init__(self, type_id: str, image_path: str = None):
        super().__init__(object_id=type_id)
        self.type_id = type_id
        self.furniture_color = color_from_string(type_id)
        self._scaled_cache: Dict[float, pygame.Surface] = {}
        self.set_image_path(image_path)

    def set_image_path(self, path: Optional[str]):
        self.image_path = path
        self.image = None
        self._scaled_cache.clear()

        if path and os.path.exists(path):
            try:
                self.image = pygame.image.load(path).convert_alpha()
            except Exception as e:
                print(f"[Warning] Не удалось загрузить изображение {path}: {e}")

        self._update_base_scale()

    def _update_base_scale(self):
        if self.image:
            max_dim = max(self.image.get_width(), self.image.get_height())
            if max_dim > 0:
                self.base_scale = min(1.0, 96.0 / max_dim)
            else:
                self.base_scale = 1.0
        else:
            self.base_scale = 1.0

    def render(self, surface: pygame.Surface, view: WorldView):
        if not self.visible:
            return

        if self.image:
            fw, fl = self.footprint_size
            cx, cy = view.world_to_screen(self.wx + fw / 2, self.wy + fl / 2, self.wz)

            scale = round(max(0.05, self.size * self.base_scale * view.scale), 2)
            img = self._scaled_cache.get(scale)

            if img is None:
                w = max(1, int(self.image.get_width() * scale))
                h = max(1, int(self.image.get_height() * scale))
                img = pygame.transform.scale(self.image, (w, h))

                if len(self._scaled_cache) > 64:
                    self._scaled_cache.clear()

                self._scaled_cache[scale] = img

            rect = img.get_rect(midbottom=(cx, cy))
            surface.blit(img, rect)
        else:
            pts = self.footprint_points(view)
            pygame.draw.polygon(surface, self.furniture_color or (200, 100, 100), pts)
            pygame.draw.polygon(surface, (18, 18, 24), pts, 1)

    def from_dict(self, data: dict):
        data = dict(data)
        image_path = data.pop("image_path", self.image_path)

        for key, val in data.items():
            if hasattr(self, key) and key not in ("image", "_scaled_cache", "class"):
                setattr(self, key, val)

        self.set_image_path(image_path)


class BackgroundObject(WorldObject):
    def __init__(self, image_path: Optional[str], wx: float, wy: float):
        super().__init__(object_id="background", layer="background")
        self.type_id = "background"
        self.selectable = False
        self.solid = False
        self.wx = wx
        self.wy = wy
        self.set_image_path(image_path)

    def set_image_path(self, path: Optional[str]):
        self.image_path = path
        self.image = None

        if path and os.path.exists(path):
            try:
                self.image = pygame.image.load(path).convert_alpha()
            except Exception as e:
                print(f"[Warning] Не удалось загрузить фон {path}: {e}")

    @property
    def sort_depth(self) -> float:
        return -9999.0

    def render(self, surface: pygame.Surface, view: WorldView):
        if not self.visible:
            return

        sx, sy = view.world_to_screen(self.wx, self.wy, self.wz)

        if self.image:
            rect = self.image.get_rect(center=(sx, sy))
            surface.blit(self.image, rect)
        else:
            font = pygame.font.SysFont(None, 20)
            text = font.render("BG missing", True, (255, 90, 90))
            surface.blit(text, text.get_rect(center=(sx, sy)))

    def from_dict(self, data: dict):
        data = dict(data)
        image_path = data.pop("image_path", self.image_path)

        for key, val in data.items():
            if hasattr(self, key) and key not in ("image", "class"):
                setattr(self, key, val)

        self.set_image_path(image_path)


# ============================================================
# WORLD + OCCUPANCY MAP
# ============================================================

class World:
    def __init__(self, view: WorldView, cols: int, rows: int):
        self.view = view
        self.cols = cols
        self.rows = rows
        self.objects: List[WorldObject] = []
        self.running = True
        self.selected_object: Optional[WorldObject] = None

        self.occupancy: set[Tuple[int, int]] = set()
        self.show_occupancy = False

    def add_object(self, obj: WorldObject):
        obj.set_world(self)
        self.objects.append(obj)
        self.sort_objects()
        self.rebuild_occupancy()

    def remove_object(self, obj: WorldObject):
        if obj in self.objects:
            self.objects.remove(obj)
            if self.selected_object == obj:
                self.selected_object = None
            self.rebuild_occupancy()

    def sort_objects(self):
        self.objects.sort(key=lambda o: o.sort_depth)

    def tick(self, dt: float):
        self.sort_objects()

    def rebuild_occupancy(self, exclude: Optional[WorldObject] = None):
        self.occupancy.clear()

        for obj in self.objects:
            if obj is exclude:
                continue

            if not getattr(obj, "solid", True):
                continue

            for cell in obj.occupied_cells_at(obj.wx, obj.wy):
                x, y = cell
                if 0 <= x < self.cols and 0 <= y < self.rows:
                    self.occupancy.add(cell)

    def clamp_position(self, obj: WorldObject, x: float, y: float) -> Tuple[float, float]:
        fw, fl = obj.footprint_size
        max_x = max(0.0, self.cols - fw)
        max_y = max(0.0, self.rows - fl)
        return clamp(x, 0.0, max_x), clamp(y, 0.0, max_y)

    def can_place(
        self,
        obj: WorldObject,
        x: float,
        y: float,
        occupancy: Optional[set] = None
    ) -> bool:
        if occupancy is None:
            self.rebuild_occupancy(exclude=obj)
            occupancy = self.occupancy

        fw, fl = obj.footprint_size

        if x < -1e-6 or y < -1e-6:
            return False

        if x + fw > self.cols + 1e-6 or y + fl > self.rows + 1e-6:
            return False

        for cx, cy in obj.occupied_cells_at(x, y):
            if cx < 0 or cy < 0 or cx >= self.cols or cy >= self.rows:
                return False

            if (cx, cy) in occupancy:
                return False

        return True

    def cell_points(self, x: int, y: int):
        return [
            self.view.world_to_screen(x, y),
            self.view.world_to_screen(x + 1, y),
            self.view.world_to_screen(x + 1, y + 1),
            self.view.world_to_screen(x, y + 1),
        ]

    def draw_occupancy(self, surface: pygame.Surface):
        if not self.show_occupancy:
            return

        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)

        for cx, cy in self.occupancy:
            pts = self.cell_points(cx, cy)
            pygame.draw.polygon(overlay, (255, 80, 80, 42), pts)
            pygame.draw.polygon(overlay, (255, 80, 80, 90), pts, 1)

        surface.blit(overlay, (0, 0))

    def draw_ground(self, surface: pygame.Surface):
        pts = [
            self.view.world_to_screen(0, 0),
            self.view.world_to_screen(self.cols, 0),
            self.view.world_to_screen(self.cols, self.rows),
            self.view.world_to_screen(0, self.rows),
        ]

        pygame.draw.polygon(surface, THEME["ground"], pts)
        pygame.draw.polygon(surface, THEME["grid"], pts, 1)

        for x in range(self.cols + 1):
            p1 = self.view.world_to_screen(x, 0)
            p2 = self.view.world_to_screen(x, self.rows)
            pygame.draw.line(surface, THEME["grid"], p1, p2, 1)

        for y in range(self.rows + 1):
            p1 = self.view.world_to_screen(0, y)
            p2 = self.view.world_to_screen(self.cols, y)
            pygame.draw.line(surface, THEME["grid"], p1, p2, 1)

    def render(self, surface: pygame.Surface):
        surface.fill(THEME["bg"])

        # background layer
        for obj in self.objects:
            if obj.layer == "background" and obj.visible:
                obj.render(surface, self.view)

        self.draw_ground(surface)
        self.draw_occupancy(surface)

        # normal objects
        for obj in self.objects:
            if obj.layer != "background" and obj.visible:
                obj.render(surface, self.view)

        if self.selected_object and getattr(self.selected_object, "selectable", True):
            pts = self.selected_object.footprint_points(self.view)
            pygame.draw.polygon(surface, THEME["select"], pts, 2)

    def get_object_at(self, sx: float, sy: float) -> Optional[WorldObject]:
        for obj in reversed(self.objects):
            if not getattr(obj, "selectable", True):
                continue
            if not obj.visible:
                continue

            fw, fl = obj.footprint_size
            cx, cy, cz = obj.center_world()
            ox, oy = self.view.world_to_screen(cx, cy, cz)

            if obj.image:
                radius = max(
                    12,
                    min(obj.image.get_width(), obj.image.get_height())
                    * obj.size
                    * getattr(obj, "base_scale", 1.0)
                    * self.view.scale
                    * 0.35
                )
            else:
                radius = max(12, min(fw, fl) * self.view.cell_w * self.view.scale * 0.35)

            if math.hypot(sx - ox, sy - oy) < radius:
                return obj

        return None


# ============================================================
# FFDEC ASSET EXTRACTION / SWF SCANNER
# ============================================================

class FFDecAssetExtractor:
    EXPORT_TYPES = ["image", "sprite", "shape", "frame"]

    def __init__(self):
        self.jar = os.environ.get("FFDEC_JAR", os.path.join("ffdec_20.1.0", "ffdec.jar"))
        self.swf_dir = "assets/swf"
        self.cache_dir = "assets/swf_cache"

        os.makedirs(self.swf_dir, exist_ok=True)
        os.makedirs(self.cache_dir, exist_ok=True)

        self.logs: List[str] = []
        self.failed_swfs = set()

    def log(self, msg: str):
        print(msg)
        self.logs.append(msg)

    def normalize_swf(self, name: str) -> str:
        if not name:
            return ""
        if not name.lower().endswith(".swf"):
            name += ".swf"
        return os.path.basename(name)

    def find_swf(self, swf_name: str) -> Optional[str]:
        name = self.normalize_swf(swf_name)
        if not name:
            return None

        candidates = [
            os.path.join(self.swf_dir, name),
            name,
            os.path.join("assets", name),
        ]

        for c in candidates:
            if os.path.exists(c):
                return os.path.abspath(c)

        return None

    def out_dir_for(self, swf_name: str) -> str:
        name = self.normalize_swf(swf_name)
        base = os.path.splitext(name)[0]
        return os.path.abspath(os.path.join(self.cache_dir, base))

    def contains_images(self, folder: str) -> bool:
        if not os.path.isdir(folder):
            return False

        for root, _, files in os.walk(folder):
            for f in files:
                if os.path.splitext(f)[1].lower() in IMAGE_EXTS:
                    return True
        return False

    def ensure_extracted(self, swf_name: str, character_id: Optional[str] = None, force: bool = False) -> bool:
        name = self.normalize_swf(swf_name)
        if not name:
            return False

        if name in self.failed_swfs and not force:
            return False

        swf_path = self.find_swf(name)
        out_dir = self.out_dir_for(name)

        if not swf_path:
            self.log(f"[FFDec] SWF не найден: {name}. Положите его в {self.swf_dir}/")
            self.failed_swfs.add(name)
            return False

        os.makedirs(out_dir, exist_ok=True)

        marker = os.path.join(out_dir, ".ffdec_extracted_v7")
        if os.path.exists(marker) and not force:
            return True

        if not os.path.exists(self.jar):
            self.log(f"[FFDec] Не найден ffdec.jar: {self.jar}")
            self.failed_swfs.add(name)
            return False

        success = False

        for export_type in self.EXPORT_TYPES:
            commands = []

            if character_id:
                commands.append([
                    "java", "-jar", self.jar,
                    "-export", export_type,
                    out_dir, swf_path,
                    str(character_id)
                ])

            commands.append([
                "java", "-jar", self.jar,
                "-export", export_type,
                out_dir, swf_path
            ])

            for cmd in commands:
                try:
                    p = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        errors="ignore",
                        timeout=300,
                        cwd=os.getcwd(),
                    )

                    if p.returncode == 0:
                        success = True
                        self.log(f"[FFDec] OK: {export_type} -> {os.path.basename(out_dir)}")
                        break
                    else:
                        err_lines = (p.stderr or p.stdout or "").strip().splitlines()
                        short = err_lines[-1] if err_lines else f"code {p.returncode}"
                        self.log(f"[FFDec] WARN {export_type}: {short}")

                except FileNotFoundError:
                    self.log("[FFDec] Java не найдена в PATH.")
                    self.failed_swfs.add(name)
                    return False
                except subprocess.TimeoutExpired:
                    self.log(f"[FFDec] Timeout: {export_type}")
                except Exception as e:
                    self.log(f"[FFDec] Error {export_type}: {e}")

        if self.contains_images(out_dir):
            success = True

        if success:
            try:
                with open(marker, "w", encoding="utf-8") as f:
                    f.write("\n".join(self.logs[-200:]))
            except Exception:
                pass
        else:
            self.log(f"[FFDec] Не удалось извлечь ассеты из {name}. Смотрите предупреждения выше.")
            self.failed_swfs.add(name)

        return success

    def best_image(self, dirs: List[str], terms: List[str]) -> Optional[str]:
        best = None
        best_score = -1

        for d in dirs:
            if not os.path.isdir(d):
                continue

            for root, _, files in os.walk(d):
                for f in files:
                    ext = os.path.splitext(f)[1].lower()
                    if ext not in IMAGE_EXTS:
                        continue

                    full = os.path.join(root, f)
                    low_path = full.lower().replace("\\", "/")
                    base = os.path.splitext(f)[0].lower()

                    score = 0

                    for t in terms:
                        if not t:
                            continue
                        t = str(t).lower()

                        if base == t:
                            score = max(score, 100)
                        elif base.startswith(t):
                            score = max(score, 85)
                        elif t in base:
                            score = max(score, 70)
                        elif t in low_path:
                            score = max(score, 55)

                    if ext == ".png":
                        score += 3

                    if score > best_score:
                        best_score = score
                        best = full

        if best and best_score >= 55:
            return relpath_safe(best)

        return None

    def find_asset(
        self,
        symbol: Optional[str],
        swf_name: Optional[str] = None,
        character_id: Optional[str] = None,
    ) -> Optional[str]:
        terms = []

        if symbol:
            terms.append(str(symbol))
        if character_id:
            terms.append(str(character_id))

        if not terms:
            return None

        search_dirs = []

        if swf_name:
            out_dir = self.out_dir_for(swf_name)
            if os.path.exists(out_dir):
                search_dirs.append(out_dir)
        else:
            if os.path.exists(self.cache_dir):
                for d in os.listdir(self.cache_dir):
                    full = os.path.join(self.cache_dir, d)
                    if os.path.isdir(full):
                        search_dirs.append(full)

            search_dirs.append("assets/furniture")

        return self.best_image(search_dirs, terms)

    def scan_assets(self, swf_name: str, max_assets: int = 500) -> List[Tuple[str, str]]:
        """
        Автоматически сканирует извлечённые спрайты из SWF-кэша.
        Возвращает список (type_id, path).
        """
        self.ensure_extracted(swf_name)

        out_dir = self.out_dir_for(swf_name)
        if not os.path.isdir(out_dir):
            return []

        non_frames = []
        frames = []

        for root, _, files in os.walk(out_dir):
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext not in IMAGE_EXTS:
                    continue

                full = os.path.join(root, f)
                rel = os.path.relpath(full, out_dir)
                rel_no_ext = os.path.splitext(rel)[0]

                type_id = sanitize_id(rel_no_ext.replace(os.sep, "_").replace("\\", "_"))
                base = os.path.splitext(f)[0].lower()

                is_frame = (
                    base.startswith("frame")
                    or base.isdigit()
                    or re.search(r"\d{3,}$", base) is not None
                )

                item = (type_id, relpath_safe(full))

                if is_frame:
                    frames.append(item)
                else:
                    non_frames.append(item)

        result = []
        seen = set()

        # Если есть нормальные имена спрайтов — берём их.
        # Если нет — берём немного frame-файлов, чтобы хоть что-то показать.
        source = non_frames if non_frames else frames

        for type_id, path in sorted(source, key=lambda x: x[0]):
            if type_id in seen:
                continue
            seen.add(type_id)
            result.append((type_id, path))

            if len(result) >= max_assets:
                break

        return result


class AssetManager:
    def __init__(self, extractor: FFDecAssetExtractor):
        self.extractor = extractor
        self.path_cache: Dict[Tuple, Optional[str]] = {}

    def resolve_symbol(
        self,
        symbol: str,
        swf_name: str,
        character_id: Optional[str] = None,
    ) -> Optional[str]:
        key = (symbol, swf_name, character_id)
        if key in self.path_cache:
            return self.path_cache[key]

        path = self.extractor.find_asset(symbol, swf_name, character_id)

        if not path:
            self.extractor.ensure_extracted(swf_name, character_id)
            path = self.extractor.find_asset(symbol, swf_name, character_id)

        self.path_cache[key] = path
        return path

    def resolve_item(
        self,
        attrib: Dict[str, str],
        default_swf: Optional[str] = None,
        fallback_name: Optional[str] = None,
    ) -> Optional[str]:
        skin = attrib.get("skin") or attrib.get("asset")
        char_id = attrib.get("characterId") or attrib.get("character_id") or attrib.get("charId")

        if skin and "@" in skin:
            symbol, swf = skin.split("@", 1)
            return self.resolve_symbol(symbol, swf, char_id)

        symbol = attrib.get("symbol") or attrib.get("kind") or attrib.get("typeId") or fallback_name
        swf = attrib.get("swf") or attrib.get("source") or default_swf

        if symbol and swf:
            p = self.resolve_symbol(symbol, swf, char_id)
            if p:
                return p

        if symbol:
            p = self.extractor.find_asset(symbol, None, char_id)
            if p:
                return p

            for ext in IMAGE_EXTS:
                local = os.path.join("assets/furniture", f"{symbol}{ext}")
                if os.path.exists(local):
                    return relpath_safe(local)

        return None


# ============================================================
# XML MAP LOADER
# ============================================================

class MapLoader:
    DIRECTION_MAP = {
        "N": 0,
        "NE": 1,
        "E": 2,
        "SE": 3,
        "S": 4,
        "SW": 5,
        "W": 6,
        "NW": 7,
    }

    @staticmethod
    def parse_direction(value: Optional[str]) -> int:
        if not value:
            return 0

        if str(value).isdigit():
            return int(value)

        return MapLoader.DIRECTION_MAP.get(str(value).upper(), 0)

    @staticmethod
    def load(
        xml_path: str,
        world: World,
        asset_manager: AssetManager,
        default_swf: Optional[str] = None,
    ):
        world.objects.clear()
        world.selected_object = None
        world.occupancy.clear()

        if not os.path.exists(xml_path):
            print(f"[Map] XML не найден: {xml_path}")
            return

        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except ET.ParseError as e:
            print(f"[Map] Ошибка парсинга XML: {e}")
            return

        world.cols = int(root.get("width", world.cols))
        world.rows = int(root.get("length", world.rows))

        default_swf = root.get("defaultSwf") or default_swf

        viewport = root.find("viewport")
        if viewport is not None:
            world.view.camera_x = float(viewport.get("x", 0))
            world.view.camera_y = float(viewport.get("y", 0))
        else:
            world.view.camera_x = 0
            world.view.camera_y = 0

        items = root.find("items")
        if items is None:
            return

        for item in items.findall("item"):
            cls = item.get("class", "")

            if cls == "walkingGridItem":
                continue
            if cls == "dispositionItem":
                continue

            try:
                wx = float(item.get("wx", 0))
                wy = float(item.get("wy", 0))
                wz = float(item.get("wz", 0))
            except Exception:
                continue

            if cls == "backgroundItem":
                img = asset_manager.resolve_item(item.attrib, default_swf, "background")
                obj = BackgroundObject(img, wx, wy)
                obj.wz = wz
                obj.object_id = item.get("id", "background")
                world.add_object(obj)
            else:
                kind = item.get("kind") or item.get("typeId") or cls
                img = asset_manager.resolve_item(item.attrib, default_swf, kind)

                obj = FurnitureObject(kind, img)
                obj.object_id = item.get("id") or kind
                obj.wx = wx
                obj.wy = wy
                obj.wz = wz
                obj.direction = MapLoader.parse_direction(item.get("direction"))

                try:
                    if item.get("width"):
                        obj.width = float(item.get("width"))
                    if item.get("length"):
                        obj.length = float(item.get("length"))
                    if item.get("height"):
                        obj.height = float(item.get("height"))
                    if item.get("size"):
                        obj.size = float(item.get("size"))
                except Exception:
                    pass

                world.add_object(obj)

        world.rebuild_occupancy()


# ============================================================
# APPLICATION
# ============================================================

class FurnitureEditorApp:
    def __init__(self):
        pygame.init()

        self.screen_width = 1280
        self.screen_height = 800
        self.screen = pygame.display.set_mode((self.screen_width, self.screen_height))
        pygame.display.set_caption("Penzville Isometric Editor — Floating Menu / Occupancy / SWF Scan")

        self.clock = pygame.time.Clock()
        self.running = True

        self.font_ui = pygame.font.SysFont("Segoe UI, Arial", 18)
        self.font_small = pygame.font.SysFont("Segoe UI, Arial", 14)
        self.font_mono = pygame.font.SysFont("Consolas, monospace", 14)
        self.font_title = pygame.font.SysFont("Segoe UI, Arial", 20, bold=True)

        self.view = WorldView(self.screen_width, self.screen_height)
        self.world = World(self.view, cols=12, rows=10)

        self.extractor = FFDecAssetExtractor()
        self.asset_manager = AssetManager(self.extractor)

        self.locations = {
            "House": {
                "xml": "maps/house.xml",
                "default_swf": None,
            },
            "Outside": {
                "xml": "maps/outside.xml",
                "default_swf": "couturier",
            },
        }

        self.current_location = "House"

        self.furniture_types: List[Tuple[str, str]] = []
        self.furniture_by_id: Dict[str, str] = {}

        self.load_furniture_types()
        if not self.furniture_types:
            self.create_test_furniture()

        self.ensure_sample_maps()

        self.scanned_swfs = set()
        self.scan_configured_swfs()

        # UI state
        self.dragging = False
        self.drag_object: Optional[WorldObject] = None
        self.drag_offset = (0, 0)
        self.drag_ghost: Optional[Tuple[float, float, bool]] = None

        self.camera_dragging = False
        self.camera_start = (0, 0)

        self.click_regions: List[Tuple[str, pygame.Rect, Any]] = []

        self.top_bar_rect = pygame.Rect(0, 0, self.screen_width, 46)
        self.left_panel_rect = pygame.Rect(8, 52, 110, self.screen_height - 120)
        self.bottom_bar_rect = pygame.Rect(0, self.screen_height - 32, self.screen_width, 32)
        self.floating_menu_rect: Optional[pygame.Rect] = None

        self.toolbar_scroll = 0
        self.toolbar_max_visible = 7

        self.hovered_object: Optional[WorldObject] = None
        self.show_all_hints = False
        self.snap_enabled = True

        self.thumb_cache: Dict[Tuple, pygame.Surface] = {}

        self.info_text = ""
        self.load_location(self.current_location)

    # --------------------------------------------------------
    # SETUP / LOCATIONS / SCANS
    # --------------------------------------------------------

    def ensure_sample_maps(self):
        os.makedirs("maps", exist_ok=True)
        os.makedirs("assets/swf", exist_ok=True)

        house_xml = self.locations["House"]["xml"]
        outside_xml = self.locations["Outside"]["xml"]

        if not os.path.exists(house_xml):
            house_content = """<?xml version="1.0" ?>
<map width="12" length="10">
  <viewport x="0" y="0"/>
  <items>
    <item class="landscapeItem" wz="0" wx="6" kind="стол" wy="5" width="2" length="1"/>
    <item class="sitItem" wz="0" wx="4" kind="стул" wy="4"/>
    <item class="sitItem" wz="0" wx="8" kind="стул" wy="6"/>
  </items>
</map>
"""
            with open(house_xml, "w", encoding="utf-8") as f:
                f.write(house_content)

        if not os.path.exists(outside_xml):
            outside_content = """<?xml version="1.0" ?>
<map width="28" length="22" defaultSwf="couturier">
  <viewport x="0" y="120"/>
  <items>
    <item class="backgroundItem" wx="14" wy="11" skin="CouturierBackground@couturier" characterId="156"/>
    <item class="landscapeItem" wz="0" wx="14" kind="couturierTable" wy="14" id="landscapeItem5" swf="couturier" width="2" length="2"/>
    <item class="sitItem" wz="0" direction="SE" wx="11" kind="couturierPaddedStool" wy="14.5" id="sitItem4" swf="couturier"/>
    <item class="sitItem" wz="0" direction="SW" wx="5" kind="couturierBench" wy="4" id="sitItem6" swf="couturier" width="2" length="1"/>
  </items>
</map>
"""
            with open(outside_xml, "w", encoding="utf-8") as f:
                f.write(outside_content)

    def load_furniture_types(self):
        folder = "assets/furniture"
        if not os.path.exists(folder):
            os.makedirs(folder)

        for fname in os.listdir(folder):
            if fname.lower().endswith(tuple(IMAGE_EXTS)):
                type_id = os.path.splitext(fname)[0]
                path = os.path.join(folder, fname)
                self.add_furniture_type(type_id, path)

    def create_test_furniture(self):
        folder = "assets/furniture"
        os.makedirs(folder, exist_ok=True)

        colors = [
            (255, 0, 0),
            (0, 255, 0),
            (0, 0, 255),
            (255, 255, 0),
            (255, 0, 255),
            (0, 255, 255),
        ]
        names = ["стол", "стул", "шкаф", "кровать", "диван", "кресло"]

        for color, name in zip(colors, names):
            surf = pygame.Surface((64, 64), pygame.SRCALPHA)
            surf.fill((0, 0, 0, 0))
            pygame.draw.rect(surf, color, (8, 8, 48, 48))

            font = pygame.font.SysFont(None, 20)
            text = font.render(name[:2], True, (255, 255, 255))
            surf.blit(text, (16, 20))

            path = os.path.join(folder, f"{name}.png")
            pygame.image.save(surf, path)
            self.add_furniture_type(name, path)

    def add_furniture_type(self, type_id: str, path: str) -> bool:
        if type_id in self.furniture_by_id:
            return False

        self.furniture_by_id[type_id] = path
        self.furniture_types.append((type_id, path))
        return True

    def scan_configured_swfs(self):
        for cfg in self.locations.values():
            swf = cfg.get("default_swf")
            if swf:
                self.scan_swf(swf, force=False)

    def scan_swf(self, swf_name: str, force: bool = False):
        if not swf_name:
            return

        if swf_name in self.scanned_swfs and not force:
            return

        assets = self.extractor.scan_assets(swf_name)
        added = 0

        for type_id, path in assets:
            if self.add_furniture_type(type_id, path):
                added += 1

        self.scanned_swfs.add(swf_name)
        print(f"[SWF] {swf_name}: найдено {len(assets)}, добавлено {added}")

    def scan_current_swf(self, force: bool = False):
        swf = self.locations[self.current_location].get("default_swf")

        if not swf:
            for cfg in self.locations.values():
                s = cfg.get("default_swf")
                if s:
                    self.scan_swf(s, force=force)
        else:
            self.scan_swf(swf, force=force)

    def load_location(self, name: str):
        if name not in self.locations:
            return

        self.current_location = name
        cfg = self.locations[name]

        MapLoader.load(
            cfg["xml"],
            self.world,
            self.asset_manager,
            cfg.get("default_swf"),
        )

        self.world.selected_object = None
        self.update_info()
        pygame.display.set_caption(f"Penzville Isometric Editor — {name}")

    def switch_location(self):
        names = list(self.locations.keys())
        idx = names.index(self.current_location)
        self.load_location(names[(idx + 1) % len(names)])

    # --------------------------------------------------------
    # SAVE / LOAD
    # --------------------------------------------------------

    def save_scene(self):
        data = []
        for obj in self.world.objects:
            d = obj.to_dict()
            d["class"] = obj.__class__.__name__
            data.append(d)

        filename = f"scene_{self.current_location.lower()}.json"

        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        print(f"Сцена сохранена в {filename}")

    def load_scene(self):
        filename = f"scene_{self.current_location.lower()}.json"

        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Ошибка загрузки сцены: {e}")
            return

        self.world.objects.clear()
        self.world.selected_object = None
        self.world.occupancy.clear()

        default_swf = self.locations[self.current_location].get("default_swf")

        for d in data:
            cls = d.get("class", "FurnitureObject")

            if cls == "BackgroundObject":
                obj = BackgroundObject(d.get("image_path"), d.get("wx", 0), d.get("wy", 0))
                obj.from_dict(d)
                self.world.add_object(obj)

            elif cls == "FurnitureObject":
                type_id = d.get("type_id", "unknown")
                image_path = d.get("image_path")

                if not image_path or not os.path.exists(image_path):
                    found = self.furniture_by_id.get(type_id)

                    if not found:
                        found = self.asset_manager.resolve_item(
                            {"kind": type_id},
                            default_swf,
                            type_id
                        )

                    image_path = found

                obj = FurnitureObject(type_id, image_path)
                obj.from_dict(d)
                self.world.add_object(obj)

        self.world.rebuild_occupancy()
        self.update_info()
        print(f"Сцена загружена из {filename}")

    # --------------------------------------------------------
    # OCCUPANCY / PLACEMENT HELPERS
    # --------------------------------------------------------

    def find_free_spot(
        self,
        obj: WorldObject,
        prefer: Optional[Tuple[float, float]] = None,
        occupancy: Optional[set] = None
    ) -> Optional[Tuple[float, float]]:
        if occupancy is None:
            occupancy = self.world.occupancy

        fw, fl = obj.footprint_size

        if prefer is None:
            prefer = (
                max(0.0, (self.world.cols - fw) / 2),
                max(0.0, (self.world.rows - fl) / 2),
            )

        px, py = prefer

        if self.world.can_place(obj, px, py, occupancy):
            return px, py

        candidates = []

        for x in range(int(self.world.cols) + 1):
            for y in range(int(self.world.rows) + 1):
                dist = math.hypot(x - px, y - py)
                candidates.append((dist, x, y))

        candidates.sort(key=lambda v: v[0])

        for _, x, y in candidates:
            fx, fy = float(x), float(y)
            if self.world.can_place(obj, fx, fy, occupancy):
                return fx, fy

        return None

    def add_furniture_by_type(self, data: Tuple[str, Optional[str]]):
        type_id, path = data

        obj = FurnitureObject(type_id, path)

        spot = self.find_free_spot(obj)
        if spot:
            obj.wx, obj.wy = spot
        else:
            obj.wx = self.world.cols / 2
            obj.wy = self.world.rows / 2

        self.world.add_object(obj)
        self.world.selected_object = obj
        self.update_info()

    def duplicate_selected(self):
        sel = self.world.selected_object
        if not sel or not isinstance(sel, FurnitureObject):
            return

        d = sel.to_dict()
        d.pop("object_id", None)

        new_obj = FurnitureObject(sel.type_id, sel.image_path)
        new_obj.from_dict(d)

        new_obj.object_id = f"{sel.type_id}_{len(self.world.objects) + 1}"

        prefer = (sel.wx + 1.0, sel.wy + 1.0)
        spot = self.find_free_spot(new_obj, prefer=prefer)

        if spot:
            new_obj.wx, new_obj.wy = spot
        else:
            new_obj.wx = sel.wx + 1.0
            new_obj.wy = sel.wy + 1.0

        self.world.add_object(new_obj)
        self.world.selected_object = new_obj
        self.update_info()

    def modify_selected(self, action: str):
        sel = self.world.selected_object
        if not sel:
            return

        if action == "delete":
            self.world.remove_object(sel)
            self.update_info()
            return

        if action == "duplicate":
            self.duplicate_selected()
            return

        old_state = (sel.direction, sel.size, sel.wx, sel.wy)

        if action == "z_up":
            sel.wz += 0.25
            self.update_info()
            return

        if action == "z_down":
            sel.wz -= 0.25
            self.update_info()
            return

        if action == "rotate_left":
            sel.direction = (sel.direction - 1) % 8
        elif action == "rotate_right":
            sel.direction = (sel.direction + 1) % 8
        elif action == "size_up":
            sel.size = min(5.0, sel.size + 0.1)
        elif action == "size_down":
            sel.size = max(0.2, sel.size - 0.1)

        # Для поворота/размера проверяем occupancy
        self.world.rebuild_occupancy(exclude=sel)

        x, y = self.world.clamp_position(sel, sel.wx, sel.wy)

        if self.world.can_place(sel, x, y, self.world.occupancy):
            sel.wx, sel.wy = x, y
        else:
            spot = self.find_free_spot(sel, prefer=(sel.wx, sel.wy), occupancy=self.world.occupancy)
            if spot:
                sel.wx, sel.wy = spot
            else:
                sel.direction, sel.size, sel.wx, sel.wy = old_state

        self.world.rebuild_occupancy()
        self.world.sort_objects()
        self.update_info()

    # --------------------------------------------------------
    # ACTIONS / UI ACTIONS
    # --------------------------------------------------------

    def update_info(self):
        sel = self.world.selected_object
        if sel:
            fw, fl = sel.footprint_size
            self.info_text = (
                f"{self.current_location} | "
                f"{getattr(sel, 'type_id', 'object')} | "
                f"x={sel.wx:.2f}, y={sel.wy:.2f}, z={sel.wz:.2f} | "
                f"size={sel.size:.2f}, dir={sel.direction}, footprint={fw:.2f}x{fl:.2f}"
            )
        else:
            self.info_text = f"{self.current_location} | объект не выбран"

    def do_action(self, action: str, data: Any = None):
        if action == "load_location":
            self.load_location(data)

        elif action == "add_furniture":
            self.add_furniture_by_type(data)

        elif action == "toolbar_up":
            self.toolbar_scroll = max(0, self.toolbar_scroll - 1)

        elif action == "toolbar_down":
            self.toolbar_scroll += 1

        elif action == "scan_swf":
            self.scan_current_swf(force=True)

        elif action == "toggle_snap":
            self.snap_enabled = not self.snap_enabled

        elif action == "toggle_occupancy":
            self.world.show_occupancy = not self.world.show_occupancy

        elif action == "toggle_hints":
            self.show_all_hints = not self.show_all_hints

        else:
            self.modify_selected(action)

    # --------------------------------------------------------
    # INPUT
    # --------------------------------------------------------

    def get_ui_action_at(self, pos: Tuple[int, int]) -> Optional[Tuple[str, Any]]:
        for action, rect, data in reversed(self.click_regions):
            if rect.collidepoint(pos):
                return action, data
        return None

    def mouse_over_ui(self) -> bool:
        pos = pygame.mouse.get_pos()
        rects = [
            self.top_bar_rect,
            self.left_panel_rect,
            self.bottom_bar_rect,
            self.floating_menu_rect,
        ]

        for r in rects:
            if r and r.collidepoint(pos):
                return True

        return False

    def handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False

            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    ui = self.get_ui_action_at(event.pos)
                    if ui:
                        self.do_action(ui[0], ui[1])
                        continue

                    if self.mouse_over_ui():
                        continue

                    sx, sy = event.pos
                    obj = self.world.get_object_at(sx, sy)

                    if obj:
                        self.world.selected_object = obj
                        self.dragging = True
                        self.drag_object = obj

                        world_click = self.view.screen_to_world(sx, sy)

                        # offset относительно левого верхнего угла footprint
                        self.drag_offset = (
                            world_click.x - obj.wx,
                            world_click.y - obj.wy,
                        )

                        # occupancy без перетаскиваемого объекта
                        self.world.rebuild_occupancy(exclude=obj)
                        self.drag_ghost = (obj.wx, obj.wy, True)
                    else:
                        self.world.selected_object = None
                        self.dragging = False
                        self.drag_object = None
                        self.drag_ghost = None

                    self.update_info()

                elif event.button == 3:
                    if not self.mouse_over_ui():
                        self.camera_dragging = True
                        self.camera_start = event.pos

                elif event.button == 4:
                    if self.left_panel_rect.collidepoint(event.pos):
                        self.toolbar_scroll = max(0, self.toolbar_scroll - 1)
                    else:
                        self.view.scale = min(2.5, self.view.scale * 1.1)

                elif event.button == 5:
                    if self.left_panel_rect.collidepoint(event.pos):
                        self.toolbar_scroll += 1
                    else:
                        self.view.scale = max(0.4, self.view.scale / 1.1)

            elif event.type == pygame.MOUSEBUTTONUP:
                if event.button == 1:
                    if self.dragging:
                        self.world.rebuild_occupancy()

                    self.dragging = False
                    self.drag_object = None
                    self.drag_ghost = None

                elif event.button == 3:
                    self.camera_dragging = False

            elif event.type == pygame.MOUSEMOTION:
                if self.camera_dragging:
                    dx = event.pos[0] - self.camera_start[0]
                    dy = event.pos[1] - self.camera_start[1]
                    self.view.move_camera(-dx, -dy)
                    self.camera_start = event.pos

                elif self.dragging and self.drag_object:
                    sx, sy = event.pos
                    world_pos = self.view.screen_to_world(sx, sy)
                    obj = self.drag_object

                    proposed_x = world_pos.x - self.drag_offset[0]
                    proposed_y = world_pos.y - self.drag_offset[1]

                    mods = pygame.key.get_mods()
                    free_move = (not self.snap_enabled) or (mods & pygame.KMOD_ALT)

                    if free_move:
                        x, y = self.world.clamp_position(obj, proposed_x, proposed_y)
                        obj.wx, obj.wy = x, y
                        self.drag_ghost = (x, y, True)
                    else:
                        snapped_x = round(proposed_x)
                        snapped_y = round(proposed_y)

                        x, y = self.world.clamp_position(obj, snapped_x, snapped_y)
                        valid = self.world.can_place(obj, x, y, self.world.occupancy)

                        self.drag_ghost = (x, y, valid)

                        if valid:
                            obj.wx, obj.wy = x, y

                    self.update_info()

            elif event.type == pygame.KEYDOWN:
                mods = pygame.key.get_mods()

                if event.key == pygame.K_ESCAPE:
                    self.running = False

                elif event.key == pygame.K_TAB:
                    self.switch_location()

                elif event.key == pygame.K_h:
                    self.show_all_hints = not self.show_all_hints

                elif event.key == pygame.K_o:
                    self.world.show_occupancy = not self.world.show_occupancy

                elif event.key == pygame.K_g:
                    self.snap_enabled = not self.snap_enabled

                elif event.key == pygame.K_r:
                    if mods & pygame.KMOD_SHIFT:
                        self.do_action("rotate_left")
                    else:
                        self.do_action("rotate_right")

                elif event.key in (pygame.K_EQUALS, pygame.K_KP_PLUS):
                    self.do_action("size_up")

                elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    self.do_action("size_down")

                elif event.key == pygame.K_PAGEUP:
                    self.do_action("z_up")

                elif event.key == pygame.K_PAGEDOWN:
                    self.do_action("z_down")

                elif event.key == pygame.K_DELETE:
                    self.do_action("delete")

                elif event.key == pygame.K_s:
                    self.save_scene()

                elif event.key == pygame.K_l:
                    self.load_scene()

                elif event.key == pygame.K_SPACE:
                    self.view.camera_x = 0
                    self.view.camera_y = 0

    # --------------------------------------------------------
    # UI RENDER HELPERS
    # --------------------------------------------------------

    def button(
        self,
        rect: pygame.Rect,
        label: str,
        action: str,
        data: Any = None,
        active: bool = False,
        enabled: bool = True,
        font: Optional[pygame.font.Font] = None,
    ):
        font = font or self.font_small
        hover = rect.collidepoint(pygame.mouse.get_pos()) and enabled
        draw_button(self.screen, rect, label, font, hover=hover, active=active)

        if enabled:
            self.click_regions.append((action, rect, data))

    def get_thumbnail(self, path: Optional[str], key: str, w: int, h: int) -> pygame.Surface:
        cache_key = (path or key, w, h)
        if cache_key in self.thumb_cache:
            return self.thumb_cache[cache_key]

        if path and os.path.exists(path):
            try:
                img = pygame.image.load(path).convert_alpha()
                img = fit_surface(img, w, h)
            except Exception:
                img = self.make_placeholder_thumb(key, w, h)
        else:
            img = self.make_placeholder_thumb(key, w, h)

        self.thumb_cache[cache_key] = img
        return img

    def make_placeholder_thumb(self, key: str, w: int, h: int) -> pygame.Surface:
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        color = color_from_string(key)
        pygame.draw.rect(surf, color, (0, 0, w, h), border_radius=6)
        pygame.draw.rect(surf, (20, 20, 28), (0, 0, w, h), 1, border_radius=6)
        return surf

    def draw_object_label(self, obj: WorldObject, highlight: bool = False):
        cx, cy, cz = obj.center_world()
        sx, sy = self.view.world_to_screen(cx, cy, cz)

        fw, fl = obj.footprint_size

        label = (
            f"{getattr(obj, 'type_id', 'object')} "
            f"x={obj.wx:.2f}, y={obj.wy:.2f}, z={obj.wz:.2f} "
            f"({fw:.2f}x{fl:.2f})"
        )

        surf = self.font_mono.render(label, True, THEME["select"] if highlight else THEME["text"])
        rect = surf.get_rect(midbottom=(sx, sy - 36))

        bg_rect = rect.inflate(10, 6)
        draw_panel(self.screen, bg_rect, radius=6)
        self.screen.blit(surf, rect)

    # --------------------------------------------------------
    # RENDER PANELS
    # --------------------------------------------------------

    def render_top_bar(self):
        self.top_bar_rect = pygame.Rect(0, 0, self.screen_width, 46)

        pygame.draw.rect(self.screen, THEME["panel"], self.top_bar_rect)
        pygame.draw.line(
            self.screen,
            THEME["panel_border"],
            self.top_bar_rect.bottomleft,
            self.top_bar_rect.bottomright,
            1
        )

        title = self.font_title.render("Penzville Isometric Editor", True, THEME["text"])
        self.screen.blit(title, (14, 10))

        x = 300

        for name in self.locations.keys():
            rect = pygame.Rect(x, 9, 100, 28)
            self.button(
                rect,
                name,
                "load_location",
                name,
                active=(self.current_location == name),
                font=self.font_ui
            )
            x += 108

        rect = pygame.Rect(x, 9, 110, 28)
        self.button(rect, "Scan SWF", "scan_swf", font=self.font_ui)
        x += 118

        rect = pygame.Rect(x, 9, 110, 28)
        self.button(
            rect,
            f"Snap: {'ON' if self.snap_enabled else 'OFF'}",
            "toggle_snap",
            active=self.snap_enabled,
            font=self.font_ui
        )
        x += 118

        rect = pygame.Rect(x, 9, 110, 28)
        self.button(
            rect,
            f"Occ: {'ON' if self.world.show_occupancy else 'OFF'}",
            "toggle_occupancy",
            active=self.world.show_occupancy,
            font=self.font_ui
        )
        x += 118

        rect = pygame.Rect(x, 9, 110, 28)
        self.button(
            rect,
            f"Hints: {'ON' if self.show_all_hints else 'OFF'}",
            "toggle_hints",
            active=self.show_all_hints,
            font=self.font_ui
        )

    def render_toolbar(self):
        self.left_panel_rect = pygame.Rect(8, 52, 110, self.screen_height - 118)
        draw_panel(self.screen, self.left_panel_rect)

        title = self.font_small.render(
            f"Мебель ({len(self.furniture_types)})",
            True,
            THEME["text_dim"]
        )
        self.screen.blit(title, (self.left_panel_rect.left + 8, self.left_panel_rect.top + 8))

        content_top = self.left_panel_rect.top + 30
        item_h = 74
        max_visible = max(1, (self.left_panel_rect.height - 62) // item_h)
        self.toolbar_max_visible = max_visible

        max_scroll = max(0, len(self.furniture_types) - max_visible)
        self.toolbar_scroll = clamp(self.toolbar_scroll, 0, max_scroll)

        end = min(len(self.furniture_types), self.toolbar_scroll + max_visible)
        mouse = pygame.mouse.get_pos()

        for i in range(self.toolbar_scroll, end):
            type_id, path = self.furniture_types[i]

            rect = pygame.Rect(
                self.left_panel_rect.left + 6,
                content_top + (i - self.toolbar_scroll) * item_h,
                self.left_panel_rect.width - 12,
                item_h - 8
            )

            hover = rect.collidepoint(mouse)
            bg = THEME["button_hover"] if hover else THEME["button"]

            pygame.draw.rect(self.screen, bg, rect, border_radius=8)
            pygame.draw.rect(self.screen, THEME["panel_border"], rect, 1, border_radius=8)

            thumb = self.get_thumbnail(path, type_id, 44, 44)
            self.screen.blit(thumb, thumb.get_rect(center=(rect.centerx, rect.top + 26)))

            label = self.font_small.render(type_id[:10], True, THEME["text"])
            self.screen.blit(label, label.get_rect(midtop=(rect.centerx, rect.bottom - 18)))

            self.click_regions.append(("add_furniture", rect, (type_id, path)))

        if len(self.furniture_types) > max_visible:
            y = self.left_panel_rect.bottom - 28
            up_rect = pygame.Rect(self.left_panel_rect.left + 8, y, 44, 20)
            down_rect = pygame.Rect(self.left_panel_rect.right - 52, y, 44, 20)

            self.button(up_rect, "Up", "toolbar_up")
            self.button(down_rect, "Down", "toolbar_down")

    def render_floating_menu(self):
        sel = self.world.selected_object

        if not sel or self.dragging or not getattr(sel, "selectable", True):
            self.floating_menu_rect = None
            return

        cx, cy, cz = sel.center_world()
        sx, sy = self.view.world_to_screen(cx, cy, cz)

        buttons = [
            ("rotate_left", "RL"),
            ("rotate_right", "RR"),
            ("z_down", "Z-"),
            ("z_up", "Z+"),
            ("size_down", "S-"),
            ("size_up", "S+"),
            ("duplicate", "C"),
            ("delete", "X"),
        ]

        btn_w = 36
        btn_h = 24
        gap = 4
        cols = 4
        rows = 2

        panel_w = cols * (btn_w + gap) + gap
        panel_h = rows * (btn_h + gap) + gap

        rect = pygame.Rect(0, 0, panel_w, panel_h)
        rect.center = (int(sx), int(sy - 64))

        # не залезать под верхнюю панель
        if rect.top < self.top_bar_rect.bottom + 6:
            rect.center = (int(sx), int(sy + 72))

        # clamp по экрану
        rect.clamp_ip(pygame.Rect(0, self.top_bar_rect.bottom, self.screen_width, self.screen_height - self.top_bar_rect.bottom))

        self.floating_menu_rect = rect
        draw_panel(self.screen, rect, radius=8)

        for i, (action, label) in enumerate(buttons):
            col = i % cols
            row = i // cols

            brect = pygame.Rect(
                rect.left + gap + col * (btn_w + gap),
                rect.top + gap + row * (btn_h + gap),
                btn_w,
                btn_h
            )

            self.button(brect, label, action, font=self.font_small)

    def render_bottom_bar(self):
        self.bottom_bar_rect = pygame.Rect(0, self.screen_height - 32, self.screen_width, 32)

        pygame.draw.rect(self.screen, THEME["panel"], self.bottom_bar_rect)
        pygame.draw.line(
            self.screen,
            THEME["panel_border"],
            self.bottom_bar_rect.topleft,
            self.bottom_bar_rect.topright,
            1
        )

        info = self.font_mono.render(self.info_text, True, THEME["text"])
        self.screen.blit(info, (12, self.bottom_bar_rect.top + 8))

        right_text = (
            "TAB — локация | G — snap | O — occupancy | Alt — свободный drag | "
            "S — save | L — load"
        )
        right = self.font_small.render(right_text, True, THEME["text_dim"])
        self.screen.blit(right, (self.screen_width - right.get_width() - 12, self.bottom_bar_rect.top + 9))

    def render_object_labels(self):
        if self.show_all_hints:
            for obj in self.world.objects:
                if getattr(obj, "selectable", True):
                    self.draw_object_label(obj, False)

        if self.hovered_object and self.hovered_object != self.world.selected_object:
            self.draw_object_label(self.hovered_object, False)

        if self.world.selected_object:
            self.draw_object_label(self.world.selected_object, True)

    def render_placement_preview(self):
        if not self.dragging or not self.drag_object or not self.drag_ghost:
            return

        gx, gy, valid = self.drag_ghost
        obj = self.drag_object

        pts = obj.footprint_points(self.view, gx, gy)
        color = THEME["ok"] if valid else THEME["bad"]

        overlay = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        pygame.draw.polygon(overlay, color + (70,), pts)
        pygame.draw.polygon(overlay, color + (220,), pts, 2)
        self.screen.blit(overlay, (0, 0))

    def render_tooltip(self):
        if not self.hovered_object:
            return

        if self.dragging or self.camera_dragging or self.mouse_over_ui():
            return

        obj = self.hovered_object
        fw, fl = obj.footprint_size

        lines = [
            f"Object: {getattr(obj, 'type_id', 'unknown')}",
            f"Coords: x={obj.wx:.2f}, y={obj.wy:.2f}, z={obj.wz:.2f}",
            f"Footprint: {fw:.2f} x {fl:.2f}",
            f"Size: {obj.size:.2f}, Dir: {obj.direction}",
            "ЛКМ — тащить",
            "Alt — свободный drag",
        ]

        draw_tooltip(self.screen, lines, pygame.mouse.get_pos(), self.font_mono)

    # --------------------------------------------------------
    # MAIN RENDER
    # --------------------------------------------------------

    def render(self):
        self.click_regions = []

        self.world.render(self.screen)
        self.render_placement_preview()

        if self.mouse_over_ui() or self.dragging or self.camera_dragging:
            self.hovered_object = None
        else:
            self.hovered_object = self.world.get_object_at(*pygame.mouse.get_pos())

        self.render_object_labels()
        self.render_top_bar()
        self.render_toolbar()
        self.render_floating_menu()
        self.render_bottom_bar()
        self.render_tooltip()

        pygame.display.flip()

    def run(self):
        while self.running:
            dt = self.clock.tick(60) / 1000.0
            self.handle_events()
            self.world.tick(dt)
            self.render()

        pygame.quit()


if __name__ == "__main__":
    app = FurnitureEditorApp()
    app.run()
