from typing import List, Optional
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
