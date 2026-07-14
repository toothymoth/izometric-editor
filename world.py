import pygame
import json
import os
import math
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict, Any

# github.com/toothymoth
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
	# Изометрическая проекция (как основной вид игры) + и камера
	def __init__(self, width: int, height: int, cell_w: int = 64, cell_h: int = 32):
		self.width = width
		self.height = height
		self.cell_w = cell_w # ширина клетки в px
		self.cell_h = cell_h # высота клетки в px
		self.camera_x = 0
		self.camera_y = 0
		self.scale = 1.0
		"""public function WorldView(width:Number, height:Number, cellW:Number = 64, cellH:Number = 32)
		{
			_width = width;
			_height = height;
			_cellW = cellW;
			_cellH = cellH;
			_cameraX = 0;
			_cameraY = 0;
			_scale = 1.0;
		}

		public function worldToScreen(wx:Number, wy:Number, wz:Number = 0):Point
		{
			var sx:Number = (wx - wy) * (_cellW / 2) + _width / 2 - _cameraX;
			var sy:Number = (wx + wy) * (_cellH / 2) + _height / 2 - _cameraY - wz * _cellH;
			return new Point(sx * _scale, sy * _scale);
		}

		public function screenToWorld(sx:Number, sy:Number):Point3D
		{
			var sxAdj:Number = sx / _scale - (_width / 2 - _cameraX);
			var syAdj:Number = sy / _scale - (_height / 2 - _cameraY);
			var wx:Number = (sxAdj / (_cellW / 2) + syAdj / (_cellH / 2)) / 2;
			var wy:Number = (syAdj / (_cellH / 2) - sxAdj / (_cellW / 2)) / 2;
			return new Point3D(wx, wy, 0);
		}

		public function moveCamera(dx:Number, dy:Number):void
		{
			_cameraX += dx;
			_cameraY += dy;}"""
	# перевод координат нахождения объекта в игровом пространстве(координаты мира) на координаты экрана
	def world_to_screen(self, wx: float, wy: float, wz: float = 0) -> tuple:
		sx = (wx - wy) * (self.cell_w / 2) + self.width / 2 - self.camera_x
		sy = (wx + wy) * (self.cell_h / 2) + self.height / 2 - self.camera_y - wz * self.cell_h
		return sx * self.scale, sy * self.scale

	# наоборот
	def screen_to_world(self, sx: float, sy: float) -> Point3D:
		sx_adj = sx / self.scale - (self.width / 2 - self.camera_x)
		sy_adj = sy / self.scale - (self.height / 2 - self.camera_y)
		wx = (sx_adj / (self.cell_w / 2) + sy_adj / (self.cell_h / 2)) / 2
		wy = (sy_adj / (self.cell_h / 2) - sx_adj / (self.cell_w / 2)) / 2
		return Point3D(wx, wy, 0)

	def move_camera(self, dx: float, dy: float):
		self.camera_x += dx
		self.camera_y += dy


class WorldObject:
	# сами объекты мебели
	def __init__(self, object_id: str = None, layer: str = "ground"):
		self.object_id = object_id or str(id(self))
		self.layer = layer
		self.wx = 0.0
		self.wy = 0.0
		self.wz = 0.0
		self.width = 1.0
		self.length = 1.0
		self.height = 1.0
		self.visible = True
		self.direction = 0       
		self.size = 1.0          
		self.furniture_color = None
		self.world = None
		self.image = None        
		self.image_path = None   

	def set_world(self, world):
		self.world = world

	# сортировка глубины (близость отрисовки объекта к камере)
	@property
	def sort_depth(self) -> float:
		if self.world and self.world.view:
			sx, sy = self.world.view.world_to_screen(self.wx + self.width/2,
													 self.wy + self.length/2,
													 self.wz)
			return sy
		return 0

	# рендер - отрисовка
	def render(self, surface: pygame.Surface, view: WorldView):
		if not self.visible:
			return
		sx, sy = view.world_to_screen(self.wx, self.wy, self.wz)
		if self.image:
			
			w = int(self.image.get_width() * self.size)
			h = int(self.image.get_height() * self.size)
			scaled = pygame.transform.scale(self.image, (w, h))
			rect = scaled.get_rect(center=(sx, sy))
			surface.blit(scaled, rect)
		else:
			
			size = min(view.cell_w, view.cell_h) * 0.6 * self.size
			rect = pygame.Rect(sx - size/2, sy - size/2, size, size)
			color = (200, 100, 100)  
			pygame.draw.rect(surface, color, rect)
			
			font = pygame.font.SysFont(None, 14)
			text = font.render(self.object_id[:4], True, (0,0,0))
			surface.blit(text, (sx - text.get_width()//2, sy - text.get_height()//2))

	def to_dict(self) -> dict:
		return {
			'object_id': self.object_id,
			'type_id': getattr(self, 'type_id', 'unknown'),
			'wx': self.wx,
			'wy': self.wy,
			'wz': self.wz,
			'width': self.width,
			'length': self.length,
			'height': self.height,
			'direction': self.direction,
			'size': self.size,
			'furniture_color': self.furniture_color,
			'image_path': self.image_path,
		}

	def from_dict(self, data: dict):
		for key, val in data.items():
			if hasattr(self, key):
				setattr(self, key, val)

class FurnitureObject(WorldObject):
	def __init__(self, type_id: str, image_path: str = None):
		super().__init__(object_id=type_id)
		self.type_id = type_id
		self.image_path = image_path
		# берем картинки для примера размещения на поле
		if image_path and os.path.exists(image_path):
			self.image = pygame.image.load(image_path).convert_alpha()
		self.width = 1.0
		self.length = 1.0


class World:
	def __init__(self, view: WorldView, cols: int, rows: int):
		self.view = view
		self.cols = cols
		self.rows = rows
		self.objects: List[WorldObject] = []
		self.running = True
		self.selected_object: Optional[WorldObject] = None

	def add_object(self, obj: WorldObject):
		obj.set_world(self)
		self.objects.append(obj)
		self.sort_objects()

	def remove_object(self, obj: WorldObject):
		if obj in self.objects:
			self.objects.remove(obj)
			if self.selected_object == obj:
				self.selected_object = None

	def sort_objects(self):
		self.objects.sort(key=lambda o: o.sort_depth)

	def tick(self, dt: float):
		self.sort_objects()
	# общий рендер
	def render(self, surface: pygame.Surface):
		surface.fill((50, 50, 80))
		self.draw_grid(surface)
		for obj in self.objects:
			obj.render(surface, self.view)
		
		if self.selected_object:
			sx, sy = self.view.world_to_screen(self.selected_object.wx,
											   self.selected_object.wy,
											   self.selected_object.wz)
			size = 20 * self.selected_object.size
			pygame.draw.circle(surface, (255, 255, 0), (int(sx), int(sy)), int(size), 2)
	# изометрик сетка - кубики
	def draw_grid(self, surface: pygame.Surface):
		color = (100, 100, 150)
		for x in range(self.cols + 1):
			sx1, sy1 = self.view.world_to_screen(x, 0)
			sx2, sy2 = self.view.world_to_screen(x, self.rows)
			pygame.draw.line(surface, color, (sx1, sy1), (sx2, sy2), 1)
		for y in range(self.rows + 1):
			sx1, sy1 = self.view.world_to_screen(0, y)
			sx2, sy2 = self.view.world_to_screen(self.cols, y)
			pygame.draw.line(surface, color, (sx1, sy1), (sx2, sy2), 1)

	def get_object_at(self, sx: float, sy: float) -> Optional[WorldObject]:
		for obj in reversed(self.objects):
			ox, oy = self.view.world_to_screen(obj.wx, obj.wy, obj.wz)
			radius = max(10, 20 * obj.size)
			if math.hypot(sx - ox, sy - oy) < radius:
				return obj
		return None


class FurnitureEditorApp:
	def __init__(self):
		pygame.init()
		self.screen_width = 1024
		self.screen_height = 700
		self.screen = pygame.display.set_mode((self.screen_width, self.screen_height))
		pygame.display.set_caption("Редактор мебели (изометрический btw)")
		self.clock = pygame.time.Clock()
		self.running = True
		self.font = pygame.font.SysFont(None, 18)
		self.view = WorldView(self.screen_width, self.screen_height)
		self.world = World(self.view, cols=12, rows=10)
		self.furniture_types = []  
		self.load_furniture_types()
		if not self.furniture_types:
			self.create_test_furniture()
		self.dragging = False
		self.drag_object: Optional[WorldObject] = None
		self.drag_offset = (0, 0)  
		self.camera_dragging = False
		self.camera_start = (0, 0)
		self.toolbar_rects = []
		self.toolbar_scroll = 0  
		self.info_text = ""
		self.add_demo_objects()

	def load_furniture_types(self):
		# сбор картинок для мебели - объектов из папки (можно подставить свои)
		folder = "assets/furniture"
		if not os.path.exists(folder):
			os.makedirs(folder)
		for fname in os.listdir(folder):
			if fname.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
				type_id = os.path.splitext(fname)[0]
				path = os.path.join(folder, fname)
				self.furniture_types.append((type_id, path))

	def create_test_furniture(self):
		# кубики разноцветные если нет мебели в папке в виде картинок
		folder = "assets/furniture"
		if not os.path.exists(folder):
			os.makedirs(folder)
		colors = [(255,0,0), (0,255,0), (0,0,255), (255,255,0), (255,0,255), (0,255,255)]
		names = ['стол', 'стул', 'шкаф', 'кровать', 'диван', 'кресло']
		for i, (color, name) in enumerate(zip(colors, names)):
			surf = pygame.Surface((64, 64), pygame.SRCALPHA)
			surf.fill((0,0,0,0))
			pygame.draw.rect(surf, color, (8,8,48,48))
			
			font = pygame.font.SysFont(None, 20)
			text = font.render(name[:2], True, (255,255,255))
			surf.blit(text, (16, 20))
			path = os.path.join(folder, f"{name}.png")
			pygame.image.save(surf, path)
			self.furniture_types.append((name, path))

	def add_demo_objects(self):
		
		if self.furniture_types:
			for i, (type_id, path) in enumerate(self.furniture_types[:3]):
				obj = FurnitureObject(type_id, path)
				obj.wx = 2 + i * 2
				obj.wy = 2 + i * 1.5
				self.world.add_object(obj)

	
	def handle_events(self):
		for event in pygame.event.get():
			if event.type == pygame.QUIT:
				self.running = False
			elif event.type == pygame.MOUSEBUTTONDOWN:
				if event.button == 1:  
					clicked_item = self.get_toolbar_item_at(event.pos)
					if clicked_item is not None:
						type_id, path = clicked_item
						obj = FurnitureObject(type_id, path)
						obj.wx = self.world.cols / 2 + (len(self.world.objects) % 3) * 0.5
						obj.wy = self.world.rows / 2 + (len(self.world.objects) % 4) * 0.5
						self.world.add_object(obj)
						self.world.selected_object = obj
						self.update_info()
						continue
					sx, sy = event.pos
					obj = self.world.get_object_at(sx, sy)
					if obj:
						self.world.selected_object = obj
						self.dragging = True
						self.drag_object = obj
						ox, oy = self.view.world_to_screen(obj.wx, obj.wy, obj.wz)
						world_click = self.view.screen_to_world(sx, sy)
						self.drag_offset = (world_click.x - obj.wx, world_click.y - obj.wy)
						self.update_info()
					else:
						self.world.selected_object = None
						self.dragging = False
						self.drag_object = None
						self.update_info()
				elif event.button == 3:  
					self.camera_dragging = True
					self.camera_start = event.pos
				elif event.button == 4:  
					self.view.scale = min(2.0, self.view.scale * 1.1)
				elif event.button == 5:  
					self.view.scale = max(0.5, self.view.scale / 1.1)
			elif event.type == pygame.MOUSEBUTTONUP:
				if event.button == 1:
					self.dragging = False
					self.drag_object = None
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
					new_x = world_pos.x - self.drag_offset[0]
					new_y = world_pos.y - self.drag_offset[1]
					new_x = max(0, min(self.world.cols - 0.5, new_x))
					new_y = max(0, min(self.world.rows - 0.5, new_y))
					self.drag_object.wx = new_x
					self.drag_object.wy = new_y
					self.update_info()
			elif event.type == pygame.KEYDOWN:
				if event.key == pygame.K_DELETE:
					if self.world.selected_object:
						self.world.remove_object(self.world.selected_object)
						self.world.selected_object = None
						self.update_info()
				elif event.key == pygame.K_r:
					if self.world.selected_object:
						self.world.selected_object.direction = (self.world.selected_object.direction + 1) % 8
						self.update_info()
				elif event.key == pygame.K_s:
					self.save_scene()
				elif event.key == pygame.K_l:
					self.load_scene()
				elif event.key == pygame.K_SPACE:
					self.view.camera_x = 0
					self.view.camera_y = 0
	def get_toolbar_item_at(self, pos):
		# тип мебели и скоординированный путь
		x, y = pos
		for i, (type_id, path) in enumerate(self.furniture_types):
			rect = pygame.Rect(10, 10 + i * 70, 64, 64)
			if rect.collidepoint(x, y):
				return (type_id, path)
		return None

	def update_info(self):
		if self.world.selected_object:
			obj = self.world.selected_object
			self.info_text = (f"ID: {obj.object_id}, "
							  f"Поз: ({obj.wx:.2f}, {obj.wy:.2f}, {obj.wz:.1f}), "
							  f"Напр: {obj.direction}, "
							  f"Размер: {obj.size:.2f}")
		else:
			self.info_text = "Ничё не выбрано"

	def save_scene(self):
		data = []
		for obj in self.world.objects:
			if isinstance(obj, FurnitureObject):
				d = obj.to_dict()
				d['class'] = 'FurnitureObject'
				data.append(d)
		with open('scene.json', 'w', encoding='utf-8') as f:
			json.dump(data, f, indent=2)
		print("Сцена сохранена в scene.json")

	def load_scene(self):
		try:
			with open('scene.json', 'r', encoding='utf-8') as f:
				data = json.load(f)
			to_remove = [obj for obj in self.world.objects if isinstance(obj, FurnitureObject)]
			for obj in to_remove:
				self.world.remove_object(obj)
			
			for d in data:
				if d.get('class') == 'FurnitureObject':
					type_id = d.get('type_id', 'unknown')
					image_path = d.get('image_path')
					path_exists = any(p for t,p in self.furniture_types if t == type_id)
					if not path_exists and image_path and os.path.exists(image_path):
						obj = FurnitureObject(type_id, image_path)
					else:
						found_path = None
						for t,p in self.furniture_types:
							if t == type_id:
								found_path = p
								break
						if found_path:
							obj = FurnitureObject(type_id, found_path)
						else:
							obj = FurnitureObject(type_id, None)
					obj.from_dict(d)
					self.world.add_object(obj)
			self.world.selected_object = None
			self.update_info()
			print("сцена загружена из scene.json")
		except Exception as e:
			print(f"Ошибка загрузки: {e}")

	def render(self):
		self.world.render(self.screen)
		for i, (type_id, path) in enumerate(self.furniture_types):
			x = 10
			y = 10 + i * 70
			rect = pygame.Rect(x, y, 64, 64)
			pygame.draw.rect(self.screen, (200,200,200), rect, 2)
			if os.path.exists(path):
				img = pygame.image.load(path).convert_alpha()
				img = pygame.transform.scale(img, (60, 60))
				self.screen.blit(img, (x+2, y+2))
			else:
				pygame.draw.rect(self.screen, (100,100,100), (x+5, y+5, 54, 54))
			font = pygame.font.SysFont(None, 16)
			text = font.render(type_id[:10], True, (255,255,255))
			self.screen.blit(text, (x, y+65))
		info_surf = self.font.render(self.info_text, True, (255,255,255))
		self.screen.blit(info_surf, (10, self.screen_height - 30))
		hints = [
			"ЛКМ по объекту – выделить/перетащить",
			"ЛКМ по панели – добавить предмет",
			"ПКМ – перетащить камеру",
			"Колёсико – zoom",
			"R – поворот, Delete – удалить",
			"S – сохранить, L – загрузить"
		]
		for i, hint in enumerate(hints):
			h_surf = self.font.render(hint, True, (180,180,180))
			self.screen.blit(h_surf, (self.screen_width - 350, 10 + i * 20))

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