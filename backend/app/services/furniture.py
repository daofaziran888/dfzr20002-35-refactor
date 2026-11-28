"""家具配置领域服务：家具数量与占用位置（展位关系）统一校验、设计审核门禁、
通行核验入口（确认配置）和占位撤回。

登记和确认共用 passage.validate_furniture_position，不再各自处理数量与展位关系；
通行核验由 app.services.passage 统一持有，搭建进度复用同一份核验回执。
"""
from __future__ import annotations
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.services import passage


class FurnitureService(BaseModuleService):
    MODULE = "furniture"
    ENTITY = "家具方案"
    OPERATION_TERM = "确认配置"
    LIST_FIELDS = ["家具类型", "摆放位置", "数量需求", "风格色调", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["家具类型", "摆放位置", "数量需求"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认配置": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["booth", "design", "construction"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        # 数量校验（>0、格式）与占用位置的展位关系统一在此处理。
        return passage.validate_furniture_position(values)

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "确认配置":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "家具方案不存在"
            # 确认时复用登记的同一份校验：数量 + 占用位置展位关系。
            errors = passage.validate_furniture_position(entry)
            if errors:
                return False, errors[0]
            booth_no, _, _ = passage.resolve_furniture_booth(entry)
            if booth_no:
                # 设计审核门禁口径不变：该展位必须有已确认的设计方案。
                designs = store.rows("design")
                has_design = any(
                    d.get("status") == "已确认" and str(d.get("备注说明", "")) == booth_no
                    for d in designs
                )
                if not has_design:
                    return False, f"展位 {booth_no} 设计方案尚未审核，家具配置不可确认"
        return True, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "撤回记录":
            allowed, reason = self.validate_action(entry_id, action)
            if not allowed:
                return None, reason
            # 撤回配置时，连带让出该家具实际仍占用的卸货位。
            entry["status"] = self.ACTION_RULES["撤回记录"]
            entry["pending"] = True
            release = passage.release_furniture(entry_id, reason="家具配置撤回")
            message = f"{self.ENTITY}已{action}"
            if release.get("released_bays"):
                lanes = "、".join(
                    f"{b.get('车道', '')}（{b.get('卸货位', '')}）"
                    + (f"→{b.get('释放给', '')}" if b.get("释放给") else "")
                    for b in release["released_bays"]
                )
                message += f"，已让出 {lanes}"
            store.event_log.record(
                module=self.MODULE,
                entry_id=entry_id,
                action=action,
                extra={"booth_no": scoped_booth(entry), "released_bays": release.get("released_bays", [])},
            )
            return entry, message
        return super().run_action(entry_id, action)

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = self.related_rows("furniture")
        if rows:
            base["total_furniture_count"] = sum(
                passage.parse_furniture_quantity(r.get("数量需求"))[0] or 0 for r in rows
            )
        base["booth_linked"] = sum(
            1 for r in rows if scoped_booth(r)
        )
        return base

    # ---------- 通行核验（家具配置入口） ----------

    def confirm_entry(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """家具配置入口的通行核验：按家具占位展位找到通行单并完成核验。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        booth_no, _, error = passage.resolve_furniture_booth(entry)
        if error:
            return None, error
        if not booth_no:
            return None, "家具方案未关联展位，无法办理通行核验"
        if str(entry.get("status")) != "已确认":
            return None, "家具配置尚未确认，不能办理通行核验"
        result = passage.confirm_entry_for_booth(booth_no)
        return (result if result.get("ok") else None), result.get("reason", "")


def scoped_booth(container: dict[str, Any]) -> str:
    """取出家具方案关联的展位编号。"""
    return passage.resolve_furniture_booth(container)[0]
