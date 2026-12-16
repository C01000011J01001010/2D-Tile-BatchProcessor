from typing import List, Optional
from models.project_model import ProjectModel
from models.tile_order_model import TileOrderModel, TileOrderEntry
from .base_command import ICommand


class AssignTileOrderCommand(ICommand):
    def __init__(
        self,
        model: TileOrderModel,
        col: int,
        row: int,
        reuse_holes: bool = True,
    ) -> None:
        self._model = model
        self._col = col
        self._row = row
        self._reuse_holes = reuse_holes
        self._assigned_id: Optional[int] = None

    def execute(self) -> None:
        if self._model.has_coord(self._col, self._row):
            return
        if self._assigned_id is None:
            entry = self._model.assign_next(
                self._col, self._row, reuse_holes=self._reuse_holes
            )
            if entry is not None:
                self._assigned_id = entry.tile_id
        else:
            self._model.set_entry(self._col, self._row, self._assigned_id)

    def undo(self) -> None:
        self._model.remove_at(self._col, self._row)

    @property
    def description(self) -> str:
        return f"Assign Tile ({self._col}, {self._row}) -> ID {self._assigned_id}"


class UnassignTileOrderCommand(ICommand):
    """뒷순서 재정렬(Shift) 없이 해당 좌표의 타일 ID만 회수하는 커맨드."""

    def __init__(self, model: TileOrderModel, col: int, row: int) -> None:
        self._model = model
        self._col = col
        self._row = row
        self._backup_mappings: List[TileOrderEntry] = []

    def execute(self) -> None:
        self._backup_mappings = self._model.clone_mappings()
        self._model.remove_at(self._col, self._row)

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._backup_mappings
        ]

    @property
    def description(self) -> str:
        return f"Unassign Tile ({self._col}, {self._row})"


class SwapOrMoveTileOrderCommand(ICommand):
    """할당된 타일을 다른 칸으로 드래그&드롭 시 순서 교환(Swap) 또는 빈 칸 이동(Move) 수행."""

    def __init__(
        self,
        model: TileOrderModel,
        src_col: int,
        src_row: int,
        dst_col: int,
        dst_row: int,
    ) -> None:
        self._model = model
        self._src_col = src_col
        self._src_row = src_row
        self._dst_col = dst_col
        self._dst_row = dst_row
        self._backup_mappings: List[TileOrderEntry] = []
        self._is_swap: bool = False

    def execute(self) -> None:
        self._backup_mappings = self._model.clone_mappings()
        self._is_swap = self._model.has_coord(self._dst_col, self._dst_row)
        self._model.swap_or_move(
            self._src_col, self._src_row, self._dst_col, self._dst_row
        )

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._backup_mappings
        ]

    @property
    def description(self) -> str:
        action = "Swap" if self._is_swap else "Move"
        return (
            f"{action} Tile ({self._src_col}, {self._src_row}) -> "
            f"({self._dst_col}, {self._dst_row})"
        )


class BatchTileOrderCommand(ICommand):
    def __init__(
        self,
        model: TileOrderModel,
        before_mappings: List[TileOrderEntry],
        after_mappings: List[TileOrderEntry],
        desc: str = "Batch Tile Order",
    ) -> None:
        self._model = model
        self._before = [TileOrderEntry(e.tile_id, e.col, e.row) for e in before_mappings]
        self._after = [TileOrderEntry(e.tile_id, e.col, e.row) for e in after_mappings]
        self._desc = desc

    def execute(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._after
        ]

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._before
        ]

    @property
    def description(self) -> str:
        return self._desc


class ResetTileOrderCommand(ICommand):
    def __init__(self, model: TileOrderModel) -> None:
        self._model = model
        self._backup_mappings: List[TileOrderEntry] = []

    def execute(self) -> None:
        self._backup_mappings = self._model.clone_mappings()
        self._model.clear()

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._backup_mappings
        ]

    @property
    def description(self) -> str:
        return "Reset Tile Order"


class ReplaceTileOrderMappingsCommand(ICommand):
    def __init__(
        self,
        model: TileOrderModel,
        new_mappings: List[TileOrderEntry],
    ) -> None:
        self._model = model
        self._new_mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in new_mappings
        ]
        self._backup_mappings: List[TileOrderEntry] = []

    def execute(self) -> None:
        self._backup_mappings = self._model.clone_mappings()
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._new_mappings
        ]

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._backup_mappings
        ]

    @property
    def description(self) -> str:
        return f"Apply Tile Order ({len(self._new_mappings)} tiles)"


class ShiftRemoveTileOrderCommand(ICommand):
    """호환성 유지를 위해 남겨둔 제거 커맨드 (기본 동작은 재정렬 없는 단순 회수)."""

    def __init__(
        self,
        model: TileOrderModel,
        target_id: int,
        shift_subsequent: bool = False,
    ) -> None:
        self._model = model
        self._target_id = target_id
        self._shift_subsequent = shift_subsequent
        self._backup_mappings: List[TileOrderEntry] = []

    def execute(self) -> None:
        self._backup_mappings = self._model.clone_mappings()
        new_mappings = []
        for m in self._model.mappings:
            if m.tile_id < self._target_id:
                new_mappings.append(TileOrderEntry(m.tile_id, m.col, m.row))
            elif m.tile_id > self._target_id:
                new_id = m.tile_id - 1 if self._shift_subsequent else m.tile_id
                new_mappings.append(TileOrderEntry(new_id, m.col, m.row))
        self._model.mappings = new_mappings

    def undo(self) -> None:
        self._model.mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row) for e in self._backup_mappings
        ]

    @property
    def description(self) -> str:
        return f"Remove Tile ID {self._target_id}"
class ChangeTileGridSizeCommand(ICommand):
    """Tile Mapper 탭 내에서 타일 그리드 크기(W x H) 변경을 Undo/Redo 스택에 정렬하는 커맨드."""

    def __init__(
        self,
        project: ProjectModel,
        region_id: str,
        model: TileOrderModel,
        new_tile_width: int,
        new_tile_height: int,
    ) -> None:
        self._project = project
        self._region_id = region_id
        self._model = model

        reg = self._project.get_region_by_id(self._region_id)
        reg_w = reg.width if reg is not None else model.cols * model.tile_width
        reg_h = reg.height if reg is not None else model.rows * model.tile_height

        self._before_w = reg.tile_width if reg is not None else model.tile_width
        self._before_h = reg.tile_height if reg is not None else model.tile_height
        self._before_cols = model.cols
        self._before_rows = model.rows
        self._before_mappings = model.clone_mappings()

        self._after_w = max(1, int(new_tile_width))
        self._after_h = max(1, int(new_tile_height))
        self._after_cols = reg_w // self._after_w if self._after_w > 0 else 0
        self._after_rows = reg_h // self._after_h if self._after_h > 0 else 0
        self._after_mappings = [
            TileOrderEntry(e.tile_id, e.col, e.row)
            for e in self._before_mappings
            if 0 <= e.col < self._after_cols and 0 <= e.row < self._after_rows
        ]

    def _apply(
        self,
        tile_w: int,
        tile_h: int,
        cols: int,
        rows: int,
        mappings: List[TileOrderEntry],
    ) -> None:
        reg = self._project.get_region_by_id(self._region_id)
        if reg is not None:
            reg.tile_width = tile_w
            reg.tile_height = tile_h
            reg.custom_mappings = [TileOrderEntry(e.tile_id, e.col, e.row) for e in mappings]

        self._model.tile_width = tile_w
        self._model.tile_height = tile_h
        self._model.cols = cols
        self._model.rows = rows
        self._model.mappings = [TileOrderEntry(e.tile_id, e.col, e.row) for e in mappings]

    def execute(self) -> None:
        self._apply(
            self._after_w,
            self._after_h,
            self._after_cols,
            self._after_rows,
            self._after_mappings,
        )

    def undo(self) -> None:
        self._apply(
            self._before_w,
            self._before_h,
            self._before_cols,
            self._before_rows,
            self._before_mappings,
        )

    @property
    def description(self) -> str:
        return f"Change Tile Grid Size ({self._before_w}x{self._before_h} -> {self._after_w}x{self._after_h})"
