import os
from typing import Dict, Optional, Set, Tuple, Any
from PIL import Image
from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QTimer
from PySide6.QtGui import QPainter, QPen, QColor, QFont, QMouseEvent, QKeyEvent, QShowEvent
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QGroupBox,
    QFormLayout,
    QComboBox,
    QSpinBox,
    QPushButton,
    QCheckBox,
    QLabel,
    QFileDialog,
    QMessageBox,
)

from models.project_model import ProjectModel
from models.region_data import RegionData
from models.tile_order_model import TileOrderModel
from commands.base_command import CommandManager
from commands.tile_order_commands import (
    AssignTileOrderCommand,
    UnassignTileOrderCommand,
    SwapOrMoveTileOrderCommand,
    BatchTileOrderCommand,
    ResetTileOrderCommand,
    ReplaceTileOrderMappingsCommand,
    ChangeTileGridSizeCommand,
)
from services.image_service import ImageService
from services.serializer_service import ProjectSerializer
from services.export_service import TileExportService
from .canvas_base import PixelCanvasView

TILE_RULES = {
    0: "[00] 고립", 1: "[01] 북 연결", 2: "[02] 동 연결", 3: "[03] 남 연결", 4: "[04] 서 연결",
    5: "[05] 남북 직선", 6: "[06] 동서 직선", 7: "[07] 북동 코너 (대각 x)", 8: "[08] 북동 코너 (대각 o)",
    9: "[09] 동남 코너 (대각 x)", 10: "[10] 동남 코너 (대각 o)", 11: "[11] 남서 코너 (대각 x)", 12: "[12] 남서 코너 (대각 o)",
    13: "[13] 서북 코너 (대각 x)", 14: "[14] 서북 코너 (대각 o)", 15: "[15] 서쪽 끊긴 T자 (대각 둘다 x)",
    16: "[16] 서쪽 끊긴 T자 (북동만 o)", 17: "[17] 서쪽 끊긴 T자 (동남만 o)", 18: "[18] 서쪽 끊긴 T자 (대각 둘다 o)",
    19: "[19] 북쪽 끊긴 T자 (대각 둘다 x)", 20: "[20] 북쪽 끊긴 T자 (동남만 o)", 21: "[21] 북쪽 끊긴 T자 (남서만 o)",
    22: "[22] 북쪽 끊긴 T자 (대각 둘다 o)", 23: "[23] 동쪽 끊긴 T자 (대각 둘다 x)", 24: "[24] 동쪽 끊긴 T자 (남서만 o)",
    25: "[25] 동쪽 끊긴 T자 (서북만 o)", 26: "[26] 동쪽 끊긴 T자 (대각 둘다 o)", 27: "[27] 남쪽 끊긴 T자 (대각 둘다 x)",
    28: "[28] 남쪽 끊긴 T자 (서북만 o)", 29: "[29] 남쪽 끊긴 T자 (북동만 o)", 30: "[30] 남쪽 끊긴 T자 (대각 둘다 o)",
    31: "[31] 십자 교차로 (대각 0개)", 32: "[32] 십자 교차로 (북동만 o)", 33: "[33] 십자 교차로 (동남만 o)",
    34: "[34] 십자 교차로 (남서만 o)", 35: "[35] 십자 교차로 (서북만 o)", 36: "[36] 십자 교차로 (북동, 동남 o)",
    37: "[37] 십자 교차로 (동남, 남서 o)", 38: "[38] 십자 교차로 (남서, 서북 o)", 39: "[39] 십자 교차로 (서북, 북동 o)",
    40: "[40] 십자 교차로 (북동, 남서 o)", 41: "[41] 십자 교차로 (서북, 동남 o)", 42: "[42] 십자 교차로 (서북만 x)",
    43: "[43] 십자 교차로 (북동만 x)", 44: "[44] 십자 교차로 (동남만 x)", 45: "[45] 십자 교차로 (남서만 x)",
    46: "[46] 십자 교차로 (대각 4개 o)",
}


class TileMapperCanvas(PixelCanvasView):
    tile_cell_clicked = Signal(int, int)
    tile_cell_dragged = Signal(int, int)
    tile_cell_right_clicked = Signal(int, int)
    tile_cell_inspected = Signal(int, int)
    tile_box_selected = Signal(int, int, int, int, bool)  # c_start, r_start, c_end, r_end, is_shift
    tile_swap_or_move_requested = Signal(int, int, int, int)  # src_col, src_row, dst_col, dst_row
    padding_digits_changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._tile_order: Optional[TileOrderModel] = None
        self._padding_digits: int = 2
        self._last_drag_cell: Tuple[int, int] = (-1, -1)
        self._inspected_cell: Tuple[int, int] = (-1, -1)

        # Box selection state (empty cell drag, Shift+drag, or Ctrl+drag)
        self._is_box_selecting: bool = False
        self._box_start_scene: QPointF = QPointF()
        self._current_box_rect: QRectF = QRectF()
        self._box_shift_active: bool = False
        self._box_force_mode: bool = False

        # Ghost preview simulation options & cached transparent cell coordinates
        self._preview_reuse_holes: bool = True
        self._preview_skip_transparent: bool = True
        self._transparent_cells: Set[Tuple[int, int]] = set()

        # Tile Drag-and-Drop state (Swap / Move)
        self._is_dragging_tile: bool = False
        self._drag_src_cell: Tuple[int, int] = (-1, -1)
        self._drag_hover_cell: Tuple[int, int] = (-1, -1)

    def set_tile_order_model(self, model: Optional[TileOrderModel]) -> None:
        self._tile_order = model
        self._is_box_selecting = False
        self._current_box_rect = QRectF()
        self._box_shift_active = False
        self._box_force_mode = False
        self._is_dragging_tile = False
        self._drag_src_cell = (-1, -1)
        self._drag_hover_cell = (-1, -1)
        if model is not None:
            self.set_grid(model.tile_width, model.tile_height, True)
        self.viewport().update()

    def set_padding_digits(self, digits: int) -> None:
        new_digits = max(1, digits)
        changed = (new_digits != self._padding_digits)
        self._padding_digits = new_digits
        self.viewport().update()
        if changed:
            self.padding_digits_changed.emit(self._padding_digits)

    def set_box_preview_options(self, reuse_holes: bool, skip_transparent: bool) -> None:
        self._preview_reuse_holes = bool(reuse_holes)
        self._preview_skip_transparent = bool(skip_transparent)
        if self._is_box_selecting:
            self.viewport().update()

    def set_transparent_cells(self, cells: Set[Tuple[int, int]]) -> None:
        self._transparent_cells = set(cells)
        if self._is_box_selecting:
            self.viewport().update()

    def _clamp_to_image(self, pt: QPointF) -> QPointF:
        max_x = max(0.0, float(self.image_width) - 0.001)
        max_y = max(0.0, float(self.image_height) - 0.001)
        x = max(0.0, min(max_x, pt.x()))
        y = max(0.0, min(max_y, pt.y()))
        return QPointF(x, y)

    def _scene_to_cell(self, pt: QPointF) -> Tuple[int, int]:
        if self._tile_order is None or self._tile_order.cols <= 0 or self._tile_order.rows <= 0:
            return (-1, -1)
        tw = max(1, self._tile_order.tile_width)
        th = max(1, self._tile_order.tile_height)
        c = max(0, min(self._tile_order.cols - 1, int(pt.x() // tw)))
        r = max(0, min(self._tile_order.rows - 1, int(pt.y() // th)))
        return (c, r)

    def compute_box_preview(
        self, c_start: int, r_start: int, c_end: int, r_end: int, is_shift: bool
    ) -> Dict[str, Any]:
        """드래그 박스 해제 시 실제 적용될 ID 할당/투명 제외/회수 결과를 실시간 시뮬레이션."""
        result: Dict[str, Any] = {
            "mode": "assign",
            "ghost_assignments": {},
            "skipped_transparent": set(),
            "unassign_targets": set(),
        }
        if self._tile_order is None:
            return result

        cells = [
            (c, r)
            for r in range(r_start, r_end + 1)
            for c in range(c_start, c_end + 1)
            if 0 <= c < self._tile_order.cols and 0 <= r < self._tile_order.rows
        ]
        if not cells:
            return result

        assigned_coords = {(m.col, m.row) for m in self._tile_order.mappings}

        if is_shift:
            result["mode"] = "unassign"
            result["unassign_targets"] = {cell for cell in cells if cell in assigned_coords}
            return result

        assignable = []
        skipped_transparent: Set[Tuple[int, int]] = set()
        for cell in cells:
            if cell not in assigned_coords:
                if self._preview_skip_transparent and cell in self._transparent_cells:
                    skipped_transparent.add(cell)
                else:
                    assignable.append(cell)

        result["skipped_transparent"] = skipped_transparent

        if assignable:
            result["mode"] = "assign"
            used = {m.tile_id for m in self._tile_order.mappings}
            ghost_assignments: Dict[Tuple[int, int], int] = {}

            if self._preview_reuse_holes:
                candidate = 0
                for cell in assignable:
                    while candidate in used:
                        candidate += 1
                    ghost_assignments[cell] = candidate
                    used.add(candidate)
                    candidate += 1
            else:
                next_val = (max(used) + 1) if used else 0
                for cell in assignable:
                    ghost_assignments[cell] = next_val
                    next_val += 1

            result["ghost_assignments"] = ghost_assignments
            return result

        # 미할당 유효 타일이 없는 경우: 드롭 시 박스 내 할당 타일 일괄 회수로 동작
        result["mode"] = "unassign"
        result["unassign_targets"] = {cell for cell in cells if cell in assigned_coords}
        return result

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._is_box_selecting and event.key() == Qt.Key.Key_Shift and not event.isAutoRepeat():
            self._box_shift_active = True
            self.viewport().update()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self._is_box_selecting and event.key() == Qt.Key.Key_Shift and not event.isAutoRepeat():
            self._box_shift_active = False
            self.viewport().update()
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            not self._space_pressed
            and self._tile_order is not None
            and self.image_width > 0
            and self.image_height > 0
            and self._tile_order.cols > 0
            and self._tile_order.rows > 0
        ):
            raw_scene_pos = self.mapToScene(event.position().toPoint())
            inside_image = (
                0.0 <= raw_scene_pos.x() < self.image_width
                and 0.0 <= raw_scene_pos.y() < self.image_height
            )
            if event.button() == Qt.MouseButton.LeftButton and inside_image:
                clamped_pos = self._clamp_to_image(raw_scene_pos)
                col, row = self._scene_to_cell(clamped_pos)
                is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                is_ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)

                self._inspected_cell = (col, row)
                self.tile_cell_inspected.emit(col, row)

                # 이미 ID가 할당된 타일에서 일반 좌클릭 시작 -> Swap / Move 드래그 모드 진입
                # (Shift 또는 Ctrl 보조키가 눌려 있으면 할당 타일 위에서도 강제 박스 선택으로 분기)
                if not is_shift and not is_ctrl and self._tile_order.has_coord(col, row):
                    self._is_dragging_tile = True
                    self._drag_src_cell = (col, row)
                    self._drag_hover_cell = (col, row)
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                else:
                    # 빈 타일 또는 Shift/Ctrl 누른 상태 -> 박스 선택 / 단일 클릭 모드 진입
                    self._is_box_selecting = True
                    self._box_shift_active = is_shift
                    self._box_force_mode = is_ctrl
                    self._box_start_scene = clamped_pos
                    self._current_box_rect = QRectF(clamped_pos, clamped_pos)

                self.viewport().update()
                event.accept()
                return

            elif event.button() == Qt.MouseButton.RightButton and inside_image:
                clamped_pos = self._clamp_to_image(raw_scene_pos)
                col, row = self._scene_to_cell(clamped_pos)
                self._inspected_cell = (col, row)
                self.tile_cell_inspected.emit(col, row)
                self.viewport().update()
                self.tile_cell_right_clicked.emit(col, row)
                event.accept()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._is_panning:
            super().mouseMoveEvent(event)
            return

        if (
            self._is_dragging_tile
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and self._tile_order is not None
            and self.image_width > 0
            and self.image_height > 0
        ):
            raw_scene_pos = self.mapToScene(event.position().toPoint())
            inside_image = (
                0.0 <= raw_scene_pos.x() < self.image_width
                and 0.0 <= raw_scene_pos.y() < self.image_height
            )
            if inside_image:
                col, row = self._scene_to_cell(self._clamp_to_image(raw_scene_pos))
                if (col, row) != self._drag_hover_cell:
                    self._drag_hover_cell = (col, row)
                    if col >= 0 and row >= 0:
                        self._inspected_cell = (col, row)
                        self.tile_cell_inspected.emit(col, row)
            else:
                self._drag_hover_cell = (-1, -1)

            self.viewport().update()
            event.accept()
            return

        if (
            self._is_box_selecting
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and self._tile_order is not None
            and self.image_width > 0
            and self.image_height > 0
        ):
            self._box_shift_active = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            scene_pos = self._clamp_to_image(self.mapToScene(event.position().toPoint()))
            x1 = min(self._box_start_scene.x(), scene_pos.x())
            y1 = min(self._box_start_scene.y(), scene_pos.y())
            x2 = max(self._box_start_scene.x(), scene_pos.x())
            y2 = max(self._box_start_scene.y(), scene_pos.y())
            self._current_box_rect = QRectF(x1, y1, x2 - x1, y2 - y1)

            col, row = self._scene_to_cell(scene_pos)
            if (col, row) != self._inspected_cell and col >= 0 and row >= 0:
                self._inspected_cell = (col, row)
                self.tile_cell_inspected.emit(col, row)

            self.viewport().update()
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            self._is_dragging_tile
            and event.button() == Qt.MouseButton.LeftButton
            and self._tile_order is not None
            and self.image_width > 0
            and self.image_height > 0
        ):
            self._is_dragging_tile = False
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
                if self._space_pressed
                else Qt.CursorShape.ArrowCursor
            )
            src_col, src_row = self._drag_src_cell
            self._drag_src_cell = (-1, -1)
            self._drag_hover_cell = (-1, -1)

            raw_end_pos = self.mapToScene(event.position().toPoint())
            inside_image = (
                0.0 <= raw_end_pos.x() < self.image_width
                and 0.0 <= raw_end_pos.y() < self.image_height
            )
            if inside_image and src_col >= 0 and src_row >= 0:
                dst_col, dst_row = self._scene_to_cell(self._clamp_to_image(raw_end_pos))
                if dst_col >= 0 and dst_row >= 0:
                    if (dst_col, dst_row) == (src_col, src_row):
                        # 같은 칸에서 떼면 단일 클릭 -> 부분 취소(회수)
                        self._inspected_cell = (src_col, src_row)
                        self.tile_cell_inspected.emit(src_col, src_row)
                        self.tile_cell_clicked.emit(src_col, src_row)
                    else:
                        # 다른 칸으로 드롭 -> Swap(할당 타일) 또는 Move(빈 칸)
                        self._inspected_cell = (dst_col, dst_row)
                        self.tile_cell_inspected.emit(dst_col, dst_row)
                        self.tile_swap_or_move_requested.emit(
                            src_col, src_row, dst_col, dst_row
                        )

            self.viewport().update()
            event.accept()
            return

        if (
            self._is_box_selecting
            and event.button() == Qt.MouseButton.LeftButton
            and self._tile_order is not None
            and self.image_width > 0
            and self.image_height > 0
        ):
            was_force_box = self._box_force_mode
            self._is_box_selecting = False
            self._box_shift_active = False
            self._box_force_mode = False
            end_pos = self._clamp_to_image(self.mapToScene(event.position().toPoint()))
            start_pos = self._box_start_scene
            self._current_box_rect = QRectF()

            c0, r0 = self._scene_to_cell(start_pos)
            c1, r1 = self._scene_to_cell(end_pos)
            is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

            if c0 >= 0 and r0 >= 0 and c1 >= 0 and r1 >= 0:
                if c0 == c1 and r0 == r1:
                    self._inspected_cell = (c0, r0)
                    self.tile_cell_inspected.emit(c0, r0)
                    if not is_shift and not was_force_box:
                        self.tile_cell_clicked.emit(c0, r0)
                else:
                    c_start, c_end = min(c0, c1), max(c0, c1)
                    r_start, r_end = min(r0, r1), max(r0, r1)
                    self._inspected_cell = (c1, r1)
                    self.tile_cell_inspected.emit(c1, r1)
                    self.tile_box_selected.emit(c_start, r_start, c_end, r_end, is_shift)

            self.viewport().update()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if self._tile_order is None:
            return
        tw = self._tile_order.tile_width
        th = self._tile_order.tile_height
        font = QFont("Consolas", max(6, min(10, tw // 2)), QFont.Weight.Bold)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(font)

        for entry in self._tile_order.mappings:
            cell_rect = QRectF(entry.col * tw, entry.row * th, tw, th)
            is_drag_src = (
                self._is_dragging_tile
                and (entry.col, entry.row) == self._drag_src_cell
            )
            fill_color = QColor(255, 165, 0, 120) if is_drag_src else QColor(0, 140, 255, 95)
            border_color = QColor(255, 200, 60, 255) if is_drag_src else QColor(80, 220, 255, 230)

            painter.fillRect(cell_rect, fill_color)
            border_pen = QPen(border_color)
            border_pen.setWidth(0)
            painter.setPen(border_pen)
            painter.drawRect(cell_rect)

            text = f"{entry.tile_id:0{self._padding_digits}d}"
            painter.setPen(QColor(0, 0, 0, 220))
            painter.drawText(cell_rect.translated(0.6, 0.6), Qt.AlignmentFlag.AlignCenter, text)
            painter.setPen(QColor(255, 255, 100, 255))
            painter.drawText(cell_rect, Qt.AlignmentFlag.AlignCenter, text)

        # Draw Swap / Move drag feedback
        if (
            self._is_dragging_tile
            and self._drag_src_cell != (-1, -1)
            and self._drag_hover_cell != (-1, -1)
            and self._drag_hover_cell != self._drag_src_cell
        ):
            sc, sr = self._drag_src_cell
            dc, dr = self._drag_hover_cell
            src_rect = QRectF(sc * tw, sr * th, tw, th)
            dst_rect = QRectF(dc * tw, dr * th, tw, th)
            is_swap = self._tile_order.has_coord(dc, dr)

            m11 = self.transform().m11()
            iz = 1.0 / m11 if m11 > 0 else 1.0

            if is_swap:
                # Swap target highlight (Amber)
                painter.fillRect(dst_rect, QColor(255, 190, 40, 95))
                dst_pen = QPen(QColor(255, 210, 60, 255), max(1.8 * iz, 0.0))
                line_pen = QPen(QColor(255, 210, 60, 230), max(1.5 * iz, 0.0), Qt.PenStyle.DashLine)
            else:
                # Move target highlight (Emerald/Green)
                painter.fillRect(dst_rect, QColor(60, 230, 140, 85))
                dst_pen = QPen(QColor(80, 255, 160, 255), max(1.8 * iz, 0.0))
                line_pen = QPen(QColor(80, 255, 160, 230), max(1.5 * iz, 0.0), Qt.PenStyle.DashLine)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(dst_pen)
            painter.drawRect(dst_rect)

            painter.setPen(line_pen)
            painter.drawLine(src_rect.center(), dst_rect.center())

            # Preview dragged ID inside target cell when moving to an empty cell
            if not is_swap:
                dragged_id = self._tile_order.get_id_at(sc, sr)
                if dragged_id is not None:
                    text = f"{dragged_id:0{self._padding_digits}d}"
                    painter.setPen(QColor(220, 255, 220, 220))
                    painter.drawText(dst_rect, Qt.AlignmentFlag.AlignCenter, text)

        # Draw active box selection cells, Ghost ID preview & rubber-band
        if self._is_box_selecting and not self._current_box_rect.isEmpty():
            c0, r0 = self._scene_to_cell(self._current_box_rect.topLeft())
            c1, r1 = self._scene_to_cell(self._current_box_rect.bottomRight())
            is_unassign_preview = self._box_shift_active

            if c0 >= 0 and r0 >= 0 and c1 >= 0 and r1 >= 0 and (c0 != c1 or r0 != r1):
                c_start, c_end = min(c0, c1), max(c0, c1)
                r_start, r_end = min(r0, r1), max(r0, r1)
                sel_rect = QRectF(
                    c_start * tw,
                    r_start * th,
                    (c_end - c_start + 1) * tw,
                    (r_end - r_start + 1) * th,
                )

                preview = self.compute_box_preview(
                    c_start, r_start, c_end, r_end, self._box_shift_active
                )
                is_unassign_preview = (preview["mode"] == "unassign")

                if is_unassign_preview:
                    painter.fillRect(sel_rect, QColor(255, 80, 80, 30))
                    # 회수 대상 칸 강조 표시 (반투명 빨강 + 대각선 표시)
                    for uc, ur in preview["unassign_targets"]:
                        u_rect = QRectF(uc * tw, ur * th, tw, th)
                        painter.fillRect(u_rect, QColor(255, 65, 65, 115))
                        x_pen = QPen(QColor(255, 130, 130, 230), 0)
                        painter.setPen(x_pen)
                        painter.drawRect(u_rect)
                        margin_x = tw * 0.2
                        margin_y = th * 0.2
                        painter.drawLine(
                            QPointF(u_rect.left() + margin_x, u_rect.top() + margin_y),
                            QPointF(u_rect.right() - margin_x, u_rect.bottom() - margin_y),
                        )
                        painter.drawLine(
                            QPointF(u_rect.right() - margin_x, u_rect.top() + margin_y),
                            QPointF(u_rect.left() + margin_x, u_rect.bottom() - margin_y),
                        )

                    cell_pen = QPen(QColor(255, 100, 100, 220), 0)
                    painter.setPen(cell_pen)
                    painter.drawRect(sel_rect)
                else:
                    painter.fillRect(sel_rect, QColor(80, 255, 120, 28))

                    # 투명 제외 칸 표시 (어두운 음영 + 대각선 X)
                    for sc, sr in preview["skipped_transparent"]:
                        s_rect = QRectF(sc * tw, sr * th, tw, th)
                        painter.fillRect(s_rect, QColor(50, 50, 56, 120))
                        skip_pen = QPen(QColor(175, 175, 185, 170), 0)
                        painter.setPen(skip_pen)
                        margin_x = tw * 0.22
                        margin_y = th * 0.22
                        painter.drawLine(
                            QPointF(s_rect.left() + margin_x, s_rect.top() + margin_y),
                            QPointF(s_rect.right() - margin_x, s_rect.bottom() - margin_y),
                        )
                        painter.drawLine(
                            QPointF(s_rect.right() - margin_x, s_rect.top() + margin_y),
                            QPointF(s_rect.left() + margin_x, s_rect.bottom() - margin_y),
                        )

                    # 할당 예정 칸 고스트 ID 프리뷰 렌더링
                    ghost_border = QPen(QColor(130, 255, 175, 210), 0, Qt.PenStyle.DotLine)
                    for (gc, gr), pred_id in preview["ghost_assignments"].items():
                        g_rect = QRectF(gc * tw, gr * th, tw, th)
                        painter.fillRect(g_rect, QColor(80, 255, 140, 75))
                        painter.setPen(ghost_border)
                        painter.drawRect(g_rect)

                        ghost_text = f"{pred_id:0{self._padding_digits}d}"
                        painter.setPen(QColor(0, 0, 0, 160))
                        painter.drawText(
                            g_rect.translated(0.6, 0.6),
                            Qt.AlignmentFlag.AlignCenter,
                            ghost_text,
                        )
                        painter.setPen(QColor(190, 255, 200, 225))
                        painter.drawText(g_rect, Qt.AlignmentFlag.AlignCenter, ghost_text)

                    cell_pen = QPen(QColor(80, 255, 120, 220), 0)
                    painter.setPen(cell_pen)
                    painter.drawRect(sel_rect)

            rubber_color = (
                QColor(255, 110, 110, 255)
                if is_unassign_preview
                else QColor(80, 255, 120, 255)
            )
            box_pen = QPen(rubber_color, 0, Qt.PenStyle.DashLine)
            painter.setPen(box_pen)
            painter.drawRect(self._current_box_rect)

        # Draw inspector highlight
        if hasattr(self, "_inspected_cell") and self._inspected_cell != (-1, -1):
            icol, irow = self._inspected_cell
            if 0 <= icol < self._tile_order.cols and 0 <= irow < self._tile_order.rows:
                insp_rect = QRectF(icol * tw, irow * th, tw, th)
                m11 = self.transform().m11()
                iz = 1.0 / m11 if m11 > 0 else 1.0
                painter.setBrush(Qt.BrushStyle.NoBrush)
                pen1 = QPen(QColor(255, 0, 255, 255), max(1.5 * iz, 0.0))
                painter.setPen(pen1)
                painter.drawRect(insp_rect)
                pen2 = QPen(QColor(255, 255, 255, 255), max(0.8 * iz, 0.0), Qt.PenStyle.DashLine)
                painter.setPen(pen2)
                painter.drawRect(insp_rect)


class TileMapperTab(QWidget):
    region_order_linked = Signal()

    def __init__(self, project: ProjectModel, parent=None) -> None:
        super().__init__(parent)
        self._project = project
        self._source_image: Optional[Image.Image] = None
        self._current_region_img: Optional[Image.Image] = None
        self._tile_order = TileOrderModel()
        self._transparent_cells: Set[Tuple[int, int]] = set()

        self.command_manager = CommandManager()
        self.command_manager.add_change_listener(self._on_command_history_changed)
        self._updating_combo = False
        self._inspected_cell = (-1, -1)
        self._last_loaded_region_size: Optional[Tuple[int, int]] = None
        self._pending_fit_to_screen: bool = False
        self._build_ui()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        main_layout.addWidget(splitter)

        left_widget = QWidget(self)
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        toolbar = QHBoxLayout()
        btn_zoom_in = QPushButton("확대 (+)")
        btn_zoom_out = QPushButton("축소 (-)")
        btn_zoom_reset = QPushButton("100%")
        self.lbl_next_id = QLabel("다음 할당 ID: 00 | 할당된 타일: 0개")
        self.lbl_next_id.setStyleSheet("font-weight: bold; color: #00b4ff;")
        toolbar.addWidget(btn_zoom_in)
        toolbar.addWidget(btn_zoom_out)
        toolbar.addWidget(btn_zoom_reset)
        toolbar.addSpacing(12)
        toolbar.addWidget(self.lbl_next_id)
        toolbar.addStretch()

        self.canvas = TileMapperCanvas(self)
        self.canvas.set_tile_order_model(self._tile_order)
        left_layout.addLayout(toolbar)
        left_layout.addWidget(self.canvas, stretch=1)

        btn_zoom_in.clicked.connect(self.canvas.zoom_in)
        btn_zoom_out.clicked.connect(self.canvas.zoom_out)
        btn_zoom_reset.clicked.connect(self.canvas.reset_zoom)
        self.canvas.tile_cell_clicked.connect(self._on_tile_cell_clicked)
        self.canvas.tile_cell_right_clicked.connect(self._on_tile_cell_right_clicked)
        self.canvas.tile_cell_inspected.connect(self._on_tile_inspected)
        self.canvas.tile_box_selected.connect(self._on_tile_box_selected)
        self.canvas.tile_swap_or_move_requested.connect(self._on_tile_swap_or_move)
        self.canvas.padding_digits_changed.connect(self._on_padding_digits_changed)

        right_widget = QWidget(self)
        right_layout = QVBoxLayout(right_widget)

        reg_group = QGroupBox("1. 작업 대상 영역 (Region) 및 타일 규격")
        reg_form = QFormLayout(reg_group)
        self.combo_regions = QComboBox()
        self.combo_regions.currentIndexChanged.connect(self._on_region_combo_changed)
        self.spin_tile_w = QSpinBox()
        self.spin_tile_w.setRange(1, 1024)
        self.spin_tile_w.setValue(16)
        self.spin_tile_h = QSpinBox()
        self.spin_tile_h.setRange(1, 1024)
        self.spin_tile_h.setValue(16)
        btn_apply_tile_size = QPushButton("타일 그리드 크기 적용")
        btn_apply_tile_size.clicked.connect(self._on_apply_tile_grid_size)
        tile_size_row = QHBoxLayout()
        tile_size_row.addWidget(self.spin_tile_w)
        tile_size_row.addWidget(QLabel("x"))
        tile_size_row.addWidget(self.spin_tile_h)
        reg_form.addRow("대상 영역:", self.combo_regions)
        reg_form.addRow("타일 픽셀 (W x H):", tile_size_row)
        reg_form.addRow(btn_apply_tile_size)

        order_group = QGroupBox("2. 타일 순서 지정 (클릭 매핑 & 일괄/교환)")
        order_layout = QVBoxLayout(order_group)
        self.lbl_guide = QLabel(
            "• 좌클릭/드래그: ID 부여·회수·일괄선택 | 할당 타일 드래그: Swap/Move\n"
            "• 보조키: Ctrl+드래그(강제 박스) · Shift(인스펙터/일괄회수) [상세: 마우스 오버]"
        )
        self.lbl_guide.setWordWrap(True)
        self.lbl_guide.setStyleSheet("color: #b8c2cc;")
        self.lbl_guide.setToolTip(
            "<b>타일 순서 지정 상세 조작 안내</b><br>"
            "• <b>빈 타일 좌클릭 / 드래그</b>: 단일 또는 행우선(좌→우, 상→하) 일괄 ID 부여<br>"
            "• <b>Ctrl + 드래그</b>: 할당된 타일 위에서도 강제 박스 일괄 선택 (Swap/Move 방지)<br>"
            "• <b>할당된 타일 드래그 &amp; 드롭</b>: 다른 할당 타일과 순서 교환(Swap) / 빈 칸으로 번호 이동(Move)<br>"
            "• <b>할당된 타일 좌클릭 또는 우클릭</b>: 해당 타일 ID만 회수 (뒷순서 재정렬 없음)<br>"
            "• <b>Shift + 좌클릭 / 드래그</b>: 인스펙터 대상만 선택 / 영역 내 타일 일괄 회수<br>"
            "• <b>공통 단축키</b>: Ctrl+Z(실행 취소) · Ctrl+Y(다시 실행) · Ctrl+F(화면 맞춤) · Space+드래그(캔버스 이동)"
        )

        self.chk_skip_transparent_seq = QCheckBox("할당/이동/자동 부여 시 완전 투명 타일 건너뛰기")
        self.chk_skip_transparent_seq.setChecked(True)
        self.chk_skip_transparent_seq.toggled.connect(self._on_preview_option_changed)

        policy_row = QHBoxLayout()
        policy_row.addWidget(QLabel("빈 ID(부분취소) 발생 시:"))
        self.combo_id_policy = QComboBox()
        self.combo_id_policy.addItem("비어있는 ID부터 우선 채우기")
        self.combo_id_policy.addItem("끝 순서(최대 ID+1)부터 부여")
        self.combo_id_policy.currentIndexChanged.connect(self._on_preview_option_changed)
        policy_row.addWidget(self.combo_id_policy, stretch=1)

        btn_auto_seq = QPushButton("좌상단 -> 우하단 자동 순차 번호 부여")
        btn_reset_order = QPushButton("현재 타일 순서 모두 초기화 (Reset)")
        btn_auto_seq.clicked.connect(self._on_auto_sequential)
        btn_reset_order.clicked.connect(self._on_reset_order)

        order_layout.addWidget(self.lbl_guide)
        order_layout.addWidget(self.chk_skip_transparent_seq)
        order_layout.addLayout(policy_row)
        order_layout.addWidget(btn_auto_seq)
        order_layout.addWidget(btn_reset_order)

        file_group = QGroupBox("3. .tileorder 파일 관리 및 적용")
        file_layout = QVBoxLayout(file_group)
        self.lbl_linked_order = QLabel("연결된 파일: (없음)")
        self.lbl_linked_order.setWordWrap(True)
        self.chk_apply_same_size = QCheckBox("동일한 그리드 크기의 모든 Region에 함께 연결")
        self.chk_apply_same_size.setChecked(True)
        btn_load_order = QPushButton(".tileorder 파일 불러오기...")
        btn_save_order = QPushButton("현재 순서를 .tileorder 파일로 저장...")
        btn_unlink_order = QPushButton("연결 해제 (Unlink)")
        btn_export_single = QPushButton("현재 영역만 즉시 테스트 내보내기")

        btn_load_order.clicked.connect(self._on_load_tile_order_file)
        btn_save_order.clicked.connect(self._on_save_tile_order_file)
        btn_unlink_order.clicked.connect(self._on_unlink_tile_order)
        btn_export_single.clicked.connect(self._on_export_current_region)

        file_layout.addWidget(self.lbl_linked_order)
        file_layout.addWidget(self.chk_apply_same_size)

        btn_row = QHBoxLayout()
        btn_row.addWidget(btn_load_order)
        btn_row.addWidget(btn_unlink_order)
        file_layout.addLayout(btn_row)

        file_layout.addWidget(btn_save_order)
        file_layout.addSpacing(8)
        file_layout.addWidget(btn_export_single)

        analysis_group = QGroupBox("4. 선택 타일 정밀 분석 (Inspector)")
        analysis_layout = QVBoxLayout(analysis_group)

        self.combo_analysis_mode = QComboBox()
        self.combo_analysis_mode.addItem("0: 기본 이미지 (원본 픽셀)")
        self.combo_analysis_mode.addItem("1: 공간별 색 단일화 (3x3 평균)")

        self.lbl_analysis_preview = QLabel("타일을 클릭하여\n선택하세요")
        self.lbl_analysis_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_analysis_preview.setStyleSheet("background-color: #222222; color: #888888; border: 1px solid #444;")
        self.lbl_analysis_preview.setFixedSize(144, 144)

        # 선택 타일 메타 정보 라벨 (좌표, 할당 ID, 47타일 규칙명)
        self.lbl_analysis_meta = QLabel("좌표: -  |  할당 ID: -\n규칙: 타일을 선택하면 정보가 표시됩니다")
        self.lbl_analysis_meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_analysis_meta.setWordWrap(True)
        self.lbl_analysis_meta.setStyleSheet(
            "background-color: #1e1e22; color: #d8dee9; border: 1px solid #3c3c44; "
            "border-radius: 3px; padding: 6px; font-size: 12px;"
        )

        analysis_layout.addWidget(self.combo_analysis_mode)
        analysis_layout.addWidget(self.lbl_analysis_preview, alignment=Qt.AlignmentFlag.AlignCenter)
        analysis_layout.addWidget(self.lbl_analysis_meta)

        self.combo_analysis_mode.currentIndexChanged.connect(self._update_analysis_preview)

        right_layout.addWidget(reg_group)
        right_layout.addWidget(order_group)
        right_layout.addWidget(file_group)
        right_layout.addWidget(analysis_group)
        right_layout.addStretch()

        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        self._sync_canvas_preview_options()

    def _reuse_holes_enabled(self) -> bool:
        if hasattr(self, "combo_id_policy"):
            return self.combo_id_policy.currentIndex() == 0
        return True

    def _sync_canvas_preview_options(self) -> None:
        if hasattr(self, "canvas") and hasattr(self, "chk_skip_transparent_seq"):
            self.canvas.set_box_preview_options(
                reuse_holes=self._reuse_holes_enabled(),
                skip_transparent=self.chk_skip_transparent_seq.isChecked(),
            )

    def _on_padding_digits_changed(self, _digits: int) -> None:
        self._update_analysis_meta()
        self._update_status_labels()

    def _on_preview_option_changed(self, *_args) -> None:
        self._sync_canvas_preview_options()
        self._update_status_labels()

    def _rebuild_transparent_cell_cache(self) -> None:
        transparent: Set[Tuple[int, int]] = set()
        if self._current_region_img is not None and self._tile_order is not None:
            tw = self._tile_order.tile_width
            th = self._tile_order.tile_height
            for r in range(self._tile_order.rows):
                for c in range(self._tile_order.cols):
                    tile_img = ImageService.crop_tile(self._current_region_img, c, r, tw, th)
                    if ImageService.is_fully_transparent(tile_img):
                        transparent.add((c, r))
        self._transparent_cells = transparent
        if hasattr(self, "canvas"):
            self.canvas.set_transparent_cells(transparent)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._pending_fit_to_screen:
            QTimer.singleShot(0, self._apply_pending_fit)

    def _apply_pending_fit(self) -> None:
        if not self._pending_fit_to_screen:
            return
        if self._current_region_img is None or self.canvas.image_width <= 0:
            self._pending_fit_to_screen = False
            return
        vp = self.canvas.viewport()
        if self.isVisible() and vp.width() > 32 and vp.height() > 32:
            self._pending_fit_to_screen = False
            self.canvas.fit_to_screen()

    def set_project_and_image(
        self, project: ProjectModel, source_img: Optional[Image.Image]
    ) -> None:
        self._project = project
        self._source_image = source_img
        self._last_loaded_region_size = None
        self._pending_fit_to_screen = False
        self.refresh_region_list()

    def refresh_region_list(self, select_region_id: str = "") -> None:
        self._updating_combo = True
        prev_id = select_region_id or self.current_region_id()
        self.combo_regions.clear()
        selected_idx = 0
        for idx, reg in enumerate(self._project.regions):
            self.combo_regions.addItem(f"{reg.base_name} ({reg.width}x{reg.height})", reg.region_id)
            if reg.region_id == prev_id:
                selected_idx = idx
        if self.combo_regions.count() > 0:
            self.combo_regions.setCurrentIndex(selected_idx)
        self._updating_combo = False

        self._inspected_cell = (-1, -1)
        if self.combo_regions.count() > 0:
            self.canvas._inspected_cell = (-1, -1)
            self._inspected_cell = (-1, -1)
            self._load_selected_region()
        else:
            self._current_region_img = None
            self._last_loaded_region_size = None
            self._pending_fit_to_screen = False
            self._transparent_cells.clear()
            self.canvas.set_transparent_cells(set())
            self.canvas.set_pil_image(None)
            self._tile_order.clear()
            self.command_manager.clear()
            self._update_analysis_preview()
            self._update_status_labels()

    def current_region_id(self) -> str:
        idx = self.combo_regions.currentIndex()
        if idx < 0:
            return ""
        return str(self.combo_regions.itemData(idx))

    def current_region(self) -> Optional[RegionData]:
        return self._project.get_region_by_id(self.current_region_id())

    def _on_region_combo_changed(self, _index: int) -> None:
        if self._updating_combo:
            return
        self.canvas._inspected_cell = (-1, -1)
        self._inspected_cell = (-1, -1)
        self._load_selected_region()

    def _load_selected_region(
        self, reset_view: Optional[bool] = None, clear_history: bool = True
    ) -> None:
        reg = self.current_region()
        if reg is None or self._source_image is None:
            self._current_region_img = None
            self._last_loaded_region_size = None
            self._pending_fit_to_screen = False
            self._transparent_cells.clear()
            self.canvas.set_transparent_cells(set())
            self.canvas.set_pil_image(None)
            self._update_analysis_preview()
            return

        self.spin_tile_w.setValue(reg.tile_width)
        self.spin_tile_h.setValue(reg.tile_height)
        self._current_region_img = ImageService.crop_region(self._source_image, reg)
        self._tile_order = TileOrderModel(
            cols=reg.cols, rows=reg.rows, tile_width=reg.tile_width, tile_height=reg.tile_height
        )
        if reg.custom_mappings:
            self._tile_order.mappings = [
                e.clone() for e in reg.custom_mappings
            ]
        elif reg.tile_order_path and os.path.exists(reg.tile_order_path):
            try:
                loaded_order = ProjectSerializer.load_tile_order(reg.tile_order_path)
                self._tile_order.mappings = loaded_order.clone_mappings()
            except Exception:
                pass
        if clear_history:
            self.command_manager.clear()

        self._rebuild_transparent_cell_cache()
        self._sync_canvas_preview_options()
        self.canvas.set_padding_digits(self._project.export_config.padding_digits)
        self.canvas.set_tile_order_model(self._tile_order)

        # 이전 영역과 해상도가 같으면 현재 줌 배율·스크롤 위치를 유지하고, 크기가 달라졌을 때만 화면 맞춤 적용
        new_size = (self._current_region_img.width, self._current_region_img.height)
        if reset_view is None:
            should_fit = (
                self._last_loaded_region_size is None
                or self._last_loaded_region_size != new_size
                or self._pending_fit_to_screen
            )
        else:
            should_fit = bool(reset_view)

        if should_fit:
            self.canvas.set_pil_image(self._current_region_img, reset_view=True)
            vp = self.canvas.viewport()
            if self.isVisible() and vp.width() > 32 and vp.height() > 32:
                self._pending_fit_to_screen = False
                self.canvas.fit_to_screen()
            else:
                self._pending_fit_to_screen = True
        else:
            h_bar = self.canvas.horizontalScrollBar()
            v_bar = self.canvas.verticalScrollBar()
            prev_h = h_bar.value()
            prev_v = v_bar.value()
            self.canvas.set_pil_image(self._current_region_img, reset_view=False)
            h_bar.setValue(prev_h)
            v_bar.setValue(prev_v)

        self._last_loaded_region_size = new_size
        self._update_analysis_preview()
        self._update_status_labels()

    def _on_apply_tile_grid_size(self) -> None:
        reg = self.current_region()
        if reg is None:
            return
        new_w = self.spin_tile_w.value()
        new_h = self.spin_tile_h.value()
        if reg.tile_width == new_w and reg.tile_height == new_h:
            return

        # Tile Mapper 자체 CommandManager에 기록하여 직후 Ctrl+Z/Ctrl+Y가 즉시 동작하도록 정렬
        cmd = ChangeTileGridSizeCommand(self._project, reg.region_id, self._tile_order, new_w, new_h)
        self.command_manager.execute_command(cmd)

    def _on_tile_inspected(self, col: int, row: int) -> None:
        self._inspected_cell = (col, row)
        self._update_analysis_preview()

    def _update_analysis_meta(self) -> None:
        if not hasattr(self, "lbl_analysis_meta"):
            return
        col, row = self._inspected_cell
        if (
            col < 0
            or row < 0
            or self._current_region_img is None
            or self._tile_order is None
            or not (0 <= col < self._tile_order.cols and 0 <= row < self._tile_order.rows)
        ):
            self.lbl_analysis_meta.setText(
                "좌표: -  |  할당 ID: -\n규칙: 타일을 선택하면 정보가 표시됩니다"
            )
            return

        digits = max(1, self._project.export_config.padding_digits)
        assigned_id = self._tile_order.get_id_at(col, row)
        if assigned_id is not None:
            id_str = f"{assigned_id:0{digits}d}"
            rule_text = TILE_RULES.get(
                assigned_id, f"[{assigned_id:02d}] (사용자 정의 / 47타일 외)"
            )
            self.lbl_analysis_meta.setText(
                f"좌표: ({col}, {row})  |  할당 ID: {id_str}\n규칙: {rule_text}"
            )
        else:
            is_transparent = (col, row) in self._transparent_cells
            status_text = "미할당 (완전 투명)" if is_transparent else "미할당"
            self.lbl_analysis_meta.setText(
                f"좌표: ({col}, {row})  |  상태: {status_text}\n규칙: -"
            )

    def _update_analysis_preview(self) -> None:
        self._update_analysis_meta()

        col, row = self._inspected_cell
        if col < 0 or row < 0 or self._current_region_img is None or self._tile_order is None:
            self.lbl_analysis_preview.clear()
            self.lbl_analysis_preview.setText("타일을 클릭하여\n선택하세요")
            return

        if not (0 <= col < self._tile_order.cols and 0 <= row < self._tile_order.rows):
            self.lbl_analysis_preview.clear()
            self.lbl_analysis_preview.setText("타일을 클릭하여\n선택하세요")
            return

        tw = self._tile_order.tile_width
        th = self._tile_order.tile_height

        tile_img = ImageService.crop_tile(self._current_region_img, col, row, tw, th)

        mode = self.combo_analysis_mode.currentIndex()
        if mode == 1:
            from PIL import ImageDraw
            w, h = tile_img.size
            flat_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(flat_img)

            for r in range(3):
                for c in range(3):
                    left = int(c * w / 3)
                    top = int(r * h / 3)
                    right = int((c + 1) * w / 3) if c < 2 else w
                    bottom = int((r + 1) * h / 3) if r < 2 else h

                    if right <= left or bottom <= top:
                        continue

                    sub = tile_img.crop((left, top, right, bottom))
                    pixels = list(sub.getdata())
                    r_sum = g_sum = b_sum = count = 0
                    for px in pixels:
                        if px[3] > 0:
                            r_sum += px[0]
                            g_sum += px[1]
                            b_sum += px[2]
                            count += 1

                    if count > 0:
                        avg_color = (r_sum // count, g_sum // count, b_sum // count, 255)
                        draw.rectangle([left, top, right - 1, bottom - 1], fill=avg_color)
            tile_img = flat_img

        try:
            resample = Image.Resampling.NEAREST
        except AttributeError:
            resample = Image.NEAREST

        preview_img = tile_img.resize((144, 144), resample)

        from .canvas_base import pil_to_qpixmap
        pixmap = pil_to_qpixmap(preview_img)
        self.lbl_analysis_preview.setPixmap(pixmap)

    def _on_tile_cell_clicked(self, col: int, row: int) -> None:
        if self._current_region_img is None:
            return

        # 이미 ID가 부여된 타일 클릭 시 -> 부분 취소 (뒷순서 재정렬 없이 회수)
        if self._tile_order.has_coord(col, row):
            cmd = UnassignTileOrderCommand(self._tile_order, col, row)
            self.command_manager.execute_command(cmd)
            return

        # 빈 타일 클릭 시 -> 투명 타일 체크 후 ID 부여
        if self.chk_skip_transparent_seq.isChecked():
            if (col, row) in self._transparent_cells:
                return

        reuse_holes = self._reuse_holes_enabled()
        cmd = AssignTileOrderCommand(self._tile_order, col, row, reuse_holes=reuse_holes)
        self.command_manager.execute_command(cmd)

    def _on_tile_swap_or_move(
        self, src_col: int, src_row: int, dst_col: int, dst_row: int
    ) -> None:
        if self._current_region_img is None:
            return
        if (src_col, src_row) == (dst_col, dst_row):
            return
        if not self._tile_order.has_coord(src_col, src_row):
            return
        if not (0 <= dst_col < self._tile_order.cols and 0 <= dst_row < self._tile_order.rows):
            return

        # 빈 칸으로 이동(Move) 시 투명 타일 건너뛰기 옵션이 켜져 있으면 완전 투명 칸은 무시
        if not self._tile_order.has_coord(dst_col, dst_row) and self.chk_skip_transparent_seq.isChecked():
            if (dst_col, dst_row) in self._transparent_cells:
                return

        cmd = SwapOrMoveTileOrderCommand(
            self._tile_order, src_col, src_row, dst_col, dst_row
        )
        self.command_manager.execute_command(cmd)

    def _on_tile_box_selected(
        self, c1: int, r1: int, c2: int, r2: int, is_shift: bool
    ) -> None:
        if self._current_region_img is None:
            return

        # 행 우선 (Row-First: 좌->우, 상->하) 셀 수집
        cells = [
            (c, r)
            for r in range(r1, r2 + 1)
            for c in range(c1, c2 + 1)
            if 0 <= c < self._tile_order.cols and 0 <= r < self._tile_order.rows
        ]
        if not cells:
            return

        before_mappings = self._tile_order.clone_mappings()
        temp_model = TileOrderModel(
            cols=self._tile_order.cols,
            rows=self._tile_order.rows,
            tile_width=self._tile_order.tile_width,
            tile_height=self._tile_order.tile_height,
            mappings=self._tile_order.clone_mappings(),
        )

        if is_shift:
            # Shift + 드래그: 박스 영역 내 할당된 타일 일괄 회수 (재정렬 없음)
            removed_any = False
            for c, r in cells:
                if temp_model.remove_at(c, r):
                    removed_any = True
            if removed_any:
                cmd = BatchTileOrderCommand(
                    self._tile_order,
                    before_mappings,
                    temp_model.mappings,
                    desc="Batch Unassign Tiles",
                )
                self.command_manager.execute_command(cmd)
            return

        # 일반 드래그: 영역 내 미할당 타일들을 행 우선 순서로 일괄 할당
        reuse_holes = self._reuse_holes_enabled()
        skip_trans = self.chk_skip_transparent_seq.isChecked()
        unassigned_cells = []

        for c, r in cells:
            if not temp_model.has_coord(c, r):
                if skip_trans and (c, r) in self._transparent_cells:
                    continue
                unassigned_cells.append((c, r))

        if unassigned_cells:
            for c, r in unassigned_cells:
                temp_model.assign_next(c, r, reuse_holes=reuse_holes)
            cmd = BatchTileOrderCommand(
                self._tile_order,
                before_mappings,
                temp_model.mappings,
                desc=f"Batch Assign ({len(unassigned_cells)} tiles)",
            )
            self.command_manager.execute_command(cmd)
        else:
            removed_any = False
            for c, r in cells:
                if temp_model.remove_at(c, r):
                    removed_any = True
            if removed_any:
                cmd = BatchTileOrderCommand(
                    self._tile_order,
                    before_mappings,
                    temp_model.mappings,
                    desc="Batch Unassign Tiles",
                )
                self.command_manager.execute_command(cmd)

    def _on_tile_cell_right_clicked(self, col: int, row: int) -> None:
        # 뒷순서 재정렬(Shift) 없이 해당 타일의 번호만 회수
        if self._tile_order.has_coord(col, row):
            cmd = UnassignTileOrderCommand(self._tile_order, col, row)
            self.command_manager.execute_command(cmd)

    def _on_auto_sequential(self) -> None:
        if self._current_region_img is None:
            return
        seq_model = ImageService.generate_sequential_tile_order(
            region_img=self._current_region_img,
            tile_w=self._tile_order.tile_width,
            tile_h=self._tile_order.tile_height,
            skip_transparent=self.chk_skip_transparent_seq.isChecked(),
        )
        cmd = ReplaceTileOrderMappingsCommand(self._tile_order, seq_model.mappings)
        self.command_manager.execute_command(cmd)

    def _on_reset_order(self) -> None:
        if len(self._tile_order.mappings) == 0:
            return
        cmd = ResetTileOrderCommand(self._tile_order)
        self.command_manager.execute_command(cmd)

    def _on_load_tile_order_file(self) -> None:
        reg = self.current_region()
        if reg is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            ".tileorder 파일 열기",
            "",
            "Tile Order Files (*.tileorder *.json);;All Files (*)",
        )
        if not path:
            return
        try:
            loaded = ProjectSerializer.load_tile_order(path)
            cmd = ReplaceTileOrderMappingsCommand(self._tile_order, loaded.mappings)
            self.command_manager.execute_command(cmd)
            self._link_order_path_to_regions(reg, path)
        except Exception as exc:
            QMessageBox.critical(self, "오류", f".tileorder 로드 실패:\n{exc}")

    def _on_save_tile_order_file(self) -> None:
        reg = self.current_region()
        if reg is None:
            return
        default_name = f"{reg.base_name}.tileorder"
        path, _ = QFileDialog.getSaveFileName(
            self,
            ".tileorder 파일 저장",
            default_name,
            "Tile Order Files (*.tileorder);;JSON Files (*.json)",
        )
        if not path:
            return
        if not (path.endswith(".tileorder") or path.endswith(".json")):
            path += ".tileorder"
        try:
            ProjectSerializer.save_tile_order(self._tile_order, path)
            self._link_order_path_to_regions(reg, path)
            QMessageBox.information(self, "저장 완료", f".tileorder 파일이 저장되었습니다:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "오류", f".tileorder 저장 실패:\n{exc}")

    def _on_unlink_tile_order(self) -> None:
        reg = self.current_region()
        if reg is None or not reg.tile_order_path:
            return

        msg = QMessageBox(self)
        msg.setWindowTitle("연결 해제 (Unlink)")
        msg.setText(
            f"'{reg.base_name}' 영역의 .tileorder 파일 연결을 해제합니다.\n"
            "해제하더라도 현재 화면의 타일 순서는 안전하게 보존됩니다.\n\n"
            "어느 범위까지 연결을 해제할까요?"
        )
        btn_only_this = msg.addButton("현재 영역만 해제", QMessageBox.ButtonRole.ActionRole)
        btn_all_same = msg.addButton("동일 규격 전체 해제", QMessageBox.ButtonRole.ActionRole)
        btn_cancel = msg.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        msg.exec()

        if msg.clickedButton() == btn_cancel:
            return

        apply_to_all = msg.clickedButton() == btn_all_same

        reg.tile_order_path = ""
        reg.custom_mappings = self._tile_order.clone_mappings()
        reg.prune_out_of_bounds_mappings()

        if apply_to_all:
            for r in self._project.regions:
                if r.region_id != reg.region_id and r.cols == reg.cols and r.rows == reg.rows:
                    if r.tile_order_path:
                        r.tile_order_path = ""
                        r.custom_mappings = self._tile_order.clone_mappings()
                        r.prune_out_of_bounds_mappings()

        self._update_status_labels()
        self.region_order_linked.emit()
        win = self.window()
        if hasattr(win, "_mark_dirty"):
            win._mark_dirty()
        QMessageBox.information(
            self,
            "해제 완료",
            "연결이 안전하게 해제되었으며 타일 순서가 프로젝트 내부에 백업되었습니다.",
        )

    def _link_order_path_to_regions(self, active_reg: RegionData, order_path: str) -> None:
        active_reg.tile_order_path = order_path
        if self.chk_apply_same_size.isChecked():
            for r in self._project.regions:
                if r.cols == active_reg.cols and r.rows == active_reg.rows:
                    r.tile_order_path = order_path
                    if order_path:
                        r.custom_mappings = self._tile_order.clone_mappings()
                        r.prune_out_of_bounds_mappings()
        self._update_status_labels()
        self.region_order_linked.emit()

    def _on_export_current_region(self) -> None:
        reg = self.current_region()
        if reg is None or self._source_image is None:
            QMessageBox.warning(self, "알림", "내보낼 영역이나 원본 이미지가 없습니다.")
            return
        try:
            active_order = self._tile_order if len(self._tile_order.mappings) > 0 else None
            win = self.window()
            base_dir = (
                os.path.dirname(win._current_project_path)
                if hasattr(win, "_current_project_path") and win._current_project_path
                else ""
            )
            count = TileExportService.export_single_region(
                source_img=self._source_image,
                region=reg,
                export_config=self._project.export_config,
                tile_order=active_order,
                base_dir=base_dir,
            )
            out_dir = os.path.join(
                TileExportService.resolve_output_root(self._project.export_config.output_dir, base_dir),
                reg.base_name,
            )
            QMessageBox.information(
                self,
                "내보내기 완료",
                f"[{reg.base_name}] 영역에서 총 {count}개의 타일을 추출했습니다.\n경로: {out_dir}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "오류", f"내보내기 실패:\n{exc}")

    def _on_command_history_changed(self) -> None:
        reg = self.current_region()
        if reg is not None:
            reg.custom_mappings = self._tile_order.clone_mappings()

        grid_changed = (
            self.canvas._grid_w != self._tile_order.tile_width
            or self.canvas._grid_h != self._tile_order.tile_height
        )
        if grid_changed:
            self.spin_tile_w.setValue(self._tile_order.tile_width)
            self.spin_tile_h.setValue(self._tile_order.tile_height)
            self.canvas.set_grid(self._tile_order.tile_width, self._tile_order.tile_height, True)
            self._rebuild_transparent_cell_cache()

            col, row = self._inspected_cell
            if not (0 <= col < self._tile_order.cols and 0 <= row < self._tile_order.rows):
                self._inspected_cell = (-1, -1)
                self.canvas._inspected_cell = (-1, -1)
            self._update_analysis_preview()
            self.region_order_linked.emit()
        else:
            self._update_analysis_meta()

        self.canvas.viewport().update()
        self._update_status_labels()

    def _update_status_labels(self) -> None:
        digits = max(1, self._project.export_config.padding_digits)
        reuse_holes = self._reuse_holes_enabled()
        next_id = self._tile_order.next_id(reuse_holes=reuse_holes)
        total_cells = self._tile_order.cols * self._tile_order.rows
        rule_text = TILE_RULES.get(next_id, f"[{next_id:02d}] (사용자 정의 / 47타일 외)")

        hole_badge = ""
        if self._tile_order.has_holes():
            hole_badge = " (빈 ID 채움)" if reuse_holes else " (끝 순서 부여)"

        self.lbl_next_id.setText(
            f"다음 할당 ID: {next_id:0{digits}d}{hole_badge} ▶ {rule_text} | 할당된 타일: {len(self._tile_order.mappings)} / {total_cells}칸"
        )
        reg = self.current_region()
        if reg and reg.tile_order_path:
            self.lbl_linked_order.setText(f"연결된 파일: {reg.tile_order_path}")
        else:
            self.lbl_linked_order.setText("연결된 파일: (없음 - 단발성 인메모리 매핑으로 프로젝트 내 저장됨)")
