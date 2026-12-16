from typing import List, Optional, Tuple
from models.project_model import ProjectModel
from models.region_data import RegionData
from .base_command import ICommand


class AddRegionCommand(ICommand):
    def __init__(self, project: ProjectModel, region: RegionData) -> None:
        self._project = project
        self._region = region.clone()

    def execute(self) -> None:
        self._project.add_region(self._region.clone())

    def undo(self) -> None:
        self._project.remove_region(self._region.region_id)

    @property
    def description(self) -> str:
        return f"Add Region '{self._region.base_name}'"


class DeleteRegionCommand(ICommand):
    def __init__(self, project: ProjectModel, region_id: str) -> None:
        self._project = project
        self._region_id = region_id
        self._backup_region: Optional[RegionData] = None
        self._backup_index: int = -1

    def execute(self) -> None:
        for idx, reg in enumerate(self._project.regions):
            if reg.region_id == self._region_id:
                self._backup_index = idx
                self._backup_region = reg.clone()
                self._project.regions.pop(idx)
                break

    def undo(self) -> None:
        if self._backup_region is not None:
            insert_idx = max(0, min(self._backup_index, len(self._project.regions)))
            self._project.regions.insert(insert_idx, self._backup_region.clone())

    @property
    def description(self) -> str:
        name = self._backup_region.base_name if self._backup_region else self._region_id
        return f"Delete Region '{name}'"


class ModifyRegionCommand(ICommand):
    def __init__(
        self,
        project: ProjectModel,
        before_state: RegionData,
        after_state: RegionData,
    ) -> None:
        self._project = project
        self._before = before_state.clone()
        self._after = after_state.clone()

    def _apply_state(self, state: RegionData) -> None:
        target = self._project.get_region_by_id(state.region_id)
        if target is not None:
            target.base_name = state.base_name
            target.x = state.x
            target.y = state.y
            target.width = state.width
            target.height = state.height
            target.tile_width = state.tile_width
            target.tile_height = state.tile_height
            target.tile_order_path = state.tile_order_path
            target.custom_mappings = [e for e in state.custom_mappings]
            target.prune_out_of_bounds_mappings()

    def execute(self) -> None:
        self._apply_state(self._after)

    def undo(self) -> None:
        self._apply_state(self._before)

    @property
    def description(self) -> str:
        return f"Modify Region '{self._after.base_name}'"


class AutoSliceRegionsCommand(ICommand):
    def __init__(
        self,
        project: ProjectModel,
        new_regions: List[RegionData],
        replace_existing: bool = True,
    ) -> None:
        self._project = project
        self._new_regions = [r.clone() for r in new_regions]
        self._replace_existing = replace_existing
        self._previous_regions: List[RegionData] = []

    def execute(self) -> None:
        self._previous_regions = [r.clone() for r in self._project.regions]
        if self._replace_existing:
            self._project.regions = [r.clone() for r in self._new_regions]
        else:
            self._project.regions.extend(r.clone() for r in self._new_regions)

    def undo(self) -> None:
        self._project.regions = [r.clone() for r in self._previous_regions]

    @property
    def description(self) -> str:
        return f"Auto Slice ({len(self._new_regions)} regions)"

class BatchModifyRegionsCommand(ICommand):
    def __init__(
        self,
        project: ProjectModel,
        before_states: List[RegionData],
        after_states: List[RegionData],
    ) -> None:
        self._project = project
        self._befores = [r.clone() for r in before_states]
        self._afters = [r.clone() for r in after_states]

    def _apply(self, states: List[RegionData]) -> None:
        for state in states:
            target = self._project.get_region_by_id(state.region_id)
            if target is not None:
                target.base_name = state.base_name
                target.x = state.x
                target.y = state.y
                target.width = state.width
                target.height = state.height
                target.tile_width = state.tile_width
                target.tile_height = state.tile_height
                target.tile_order_path = state.tile_order_path
                target.custom_mappings = [e for e in state.custom_mappings]
                target.prune_out_of_bounds_mappings()

    def execute(self) -> None:
        self._apply(self._afters)

    def undo(self) -> None:
        self._apply(self._befores)

    @property
    def description(self) -> str:
        return f"Batch Modify ({len(self._afters)} regions)"
class BatchDeleteRegionsCommand(ICommand):
    """다중 선택된 여러 영역(Region)을 단일 실행 취소 단위로 일괄 삭제하는 커맨드."""

    def __init__(self, project: ProjectModel, region_ids: List[str]) -> None:
        self._project = project
        # 중복 제거 및 입력 순서 유지
        seen = set()
        self._region_ids: List[str] = []
        for r_id in region_ids:
            if r_id and r_id not in seen:
                seen.add(r_id)
                self._region_ids.append(r_id)
        self._backup_items: List[Tuple[int, RegionData]] = []

    def execute(self) -> None:
        target_set = set(self._region_ids)
        self._backup_items = []
        remaining: List[RegionData] = []
        for idx, reg in enumerate(self._project.regions):
            if reg.region_id in target_set:
                self._backup_items.append((idx, reg.clone()))
            else:
                remaining.append(reg)
        self._project.regions = remaining

    def undo(self) -> None:
        # 원래 인덱스 오름차순으로 복원하면 모든 영역이 삭제 전 위치 그대로 복구됨
        for orig_idx, reg in sorted(self._backup_items, key=lambda item: item[0]):
            insert_idx = max(0, min(orig_idx, len(self._project.regions)))
            self._project.regions.insert(insert_idx, reg.clone())

    @property
    def description(self) -> str:
        return f"Batch Delete ({len(self._backup_items) or len(self._region_ids)} regions)"
