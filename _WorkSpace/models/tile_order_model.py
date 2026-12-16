from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any


@dataclass
class TileOrderEntry:
    tile_id: int
    col: int
    row: int

    def clone(self) -> "TileOrderEntry":
        return TileOrderEntry(self.tile_id, self.col, self.row)

    def to_dict(self) -> Dict[str, int]:
        return {
            "id": self.tile_id,
            "col": self.col,
            "row": self.row,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TileOrderEntry":
        return cls(
            tile_id=int(data["id"]),
            col=int(data["col"]),
            row=int(data["row"]),
        )


@dataclass
class TileOrderModel:
    cols: int = 12
    rows: int = 4
    tile_width: int = 16
    tile_height: int = 16
    mappings: List[TileOrderEntry] = field(default_factory=list)

    def has_coord(self, col: int, row: int) -> bool:
        return any(entry.col == col and entry.row == row for entry in self.mappings)

    def get_entry(self, col: int, row: int) -> Optional[TileOrderEntry]:
        for entry in self.mappings:
            if entry.col == col and entry.row == row:
                return entry
        return None

    def get_id_at(self, col: int, row: int) -> Optional[int]:
        entry = self.get_entry(col, row)
        return entry.tile_id if entry is not None else None

    def has_holes(self) -> bool:
        if not self.mappings:
            return False
        used = {m.tile_id for m in self.mappings}
        max_id = max(used)
        return len(used) < (max_id + 1)

    def next_id(self, reuse_holes: bool = True) -> int:
        if not self.mappings:
            return 0
        used = {m.tile_id for m in self.mappings}
        if reuse_holes:
            candidate = 0
            while candidate in used:
                candidate += 1
            return candidate
        return max(used) + 1

    def set_entry(self, col: int, row: int, tile_id: int) -> TileOrderEntry:
        self.remove_at(col, row)
        entry = TileOrderEntry(tile_id=tile_id, col=col, row=row)
        self.mappings.append(entry)
        return entry

    def assign_next(self, col: int, row: int, reuse_holes: bool = True) -> Optional[TileOrderEntry]:
        if self.has_coord(col, row):
            return None
        entry = TileOrderEntry(tile_id=self.next_id(reuse_holes=reuse_holes), col=col, row=row)
        self.mappings.append(entry)
        return entry

    def remove_at(self, col: int, row: int) -> bool:
        for i, entry in enumerate(self.mappings):
            if entry.col == col and entry.row == row:
                self.mappings.pop(i)
                return True
        return False

    def swap_or_move(self, src_col: int, src_row: int, dst_col: int, dst_row: int) -> bool:
        """
        할당된 타일(src)을 대상 칸(dst)으로 드래그 & 드롭 처리:
        - dst에도 ID가 할당되어 있으면 두 타일의 위치(순서)를 교환(Swap)
        - dst가 빈 칸이면 src의 ID를 dst로 이동(Move)
        """
        if (src_col, src_row) == (dst_col, dst_row):
            return False
        if not (0 <= dst_col < self.cols and 0 <= dst_row < self.rows):
            return False

        src_entry = self.get_entry(src_col, src_row)
        if src_entry is None:
            return False

        dst_entry = self.get_entry(dst_col, dst_row)
        if dst_entry is not None:
            # Swap positions while keeping each TileOrderEntry's tile_id intact
            src_entry.col, dst_entry.col = dst_entry.col, src_entry.col
            src_entry.row, dst_entry.row = dst_entry.row, src_entry.row
        else:
            # Move to empty cell
            src_entry.col = dst_col
            src_entry.row = dst_row
        return True

    def prune_out_of_bounds(self) -> None:
        self.mappings = [
            m for m in self.mappings
            if 0 <= m.col < self.cols and 0 <= m.row < self.rows
        ]

    def clear(self) -> None:
        self.mappings.clear()

    def clone_mappings(self) -> List[TileOrderEntry]:
        return [TileOrderEntry(e.tile_id, e.col, e.row) for e in self.mappings]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cols": self.cols,
            "rows": self.rows,
            "tile_width": self.tile_width,
            "tile_height": self.tile_height,
            "mappings": [entry.to_dict() for entry in self.mappings],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TileOrderModel":
        mappings = [
            TileOrderEntry.from_dict(item)
            for item in data.get("mappings", [])
        ]
        return cls(
            cols=int(data.get("cols", 12)),
            rows=int(data.get("rows", 4)),
            tile_width=int(data.get("tile_width", 16)),
            tile_height=int(data.get("tile_height", 16)),
            mappings=mappings,
        )
