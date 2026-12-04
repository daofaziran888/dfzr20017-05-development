"""签署回执领域服务：证据册签署过程留痕，中断后原回执仍可查询。

回执由证据册「开始签署」开立，随签署完成或中断流转，不接受直接登记。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SignReceiptService(BaseModuleService):
    MODULE = "sign_receipt"
    ENTITY = "签署回执"
    OPERATION_TERM = "作废回执"
    ACTION_HOLD = None
    LIST_FIELDS = ["证据册编号", "签署专家", "材料轮次", "签署时间", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["证据册编号"]
    STATUS_ORDER = ["签署中", "已签署", "已中断", "已作废"]
    ACTION_RULES = {"作废回执": "已作废"}
    NEGATIVE_ACTIONS = ["作废回执"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return None, ["签署回执由证据册「开始签署」产生，不接受直接登记"]

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "作废回执" and entry.get("status") not in ("签署中", "已中断"):
            return None, "只有签署中或已中断的回执才能作废"
        return super()._run_action(entry_id, action, remark)
