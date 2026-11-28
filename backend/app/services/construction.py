"""搭建进度领域服务：DAG拓扑管理、前置依赖推进、环检测，以及复用通行核验回执
安排门口作业（展柜继续安装）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.services import exhibition, passage


class ConstructionService(BaseModuleService):
    MODULE = "construction"
    ENTITY = "进度节点"
    OPERATION_TERM = "更新进度"
    LIST_FIELDS = ["节点名称", "计划日期", "完成日期", "前置节点", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["节点名称", "计划日期", "前置节点"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"更新进度": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["change_order", "furniture"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        node_name = str(values.get("节点名称", "")).strip()
        if not node_name:
            errors.append("节点名称不能为空")
        # 创建后检测环
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "更新进度":
            node = store.find(self.MODULE, entry_id)
            if node is None:
                return False, "进度节点不存在"
            result = exhibition.validate_dag_advance(entry_id)
            if not result["ok"]:
                return False, result["reason"]
            # 关联了通行单的节点必须已取得通行核验回执，才能安排门口作业。
            gate = passage.validate_construction_gate(entry_id)
            if not gate["ok"]:
                return False, gate["reason"]
        return True, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None or action != "更新进度":
            return entry, message

        # 复用同一份通行核验回执：把门口作业写进事件日志，供家具配置入口反查。
        gate = passage.validate_construction_gate(entry_id)
        if gate.get("required") and gate.get("receipt"):
            receipt = gate["receipt"]
            store.event_log.record(
                module=self.MODULE,
                entry_id=entry_id,
                action="门口作业安排",
                extra={
                    "booth_no": str(entry.get("备注说明", "")),
                    "node_name": str(entry.get("节点名称", "")),
                    "receipt_no": receipt.get("回执单号", ""),
                    "ticket_no": receipt.get("通行单号", ""),
                    "gate_operations": receipt.get("门口作业", []),
                    "lane_explanations": {lane: passage.lane_release_explanation(lane)
                                          for lane in passage.LANES},
                },
            )
        return entry, message

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        cycle = exhibition.detect_cycle(rows)
        order = exhibition.build_dag_order(rows) if cycle is None else []
        base["dag_cycle"] = cycle
        base["dag_order"] = order
        base["dag_valid"] = cycle is None
        return base
