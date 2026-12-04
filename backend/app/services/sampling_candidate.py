"""取样候选领域服务：评审组按轮次批准本轮取样的候选库房。

候选被「生成今日派单」调度：被选中者转为已派单，其余有效批准回到待排班；
出勤单执行后对应候选转为已完成。两处材料各自维持出处。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import find_by_code, next_code


class SamplingCandidateService(BaseModuleService):
    MODULE = "sampling_candidate"
    ENTITY = "取样候选"
    OPERATION_TERM = "批准候选"
    ACTION_HOLD = None
    LIST_FIELDS = ["复评申请编号", "候选库房", "取样用途", "批准轮次", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["复评申请编号", "候选库房", "取样用途"]
    STATUS_ORDER = ["待批准", "已批准", "待排班", "已派单", "已完成", "已撤回"]
    ACTION_RULES = {"批准候选": "已批准", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        if not str(values.get("登记编号") or "").strip():
            values["登记编号"] = next_code(self.MODULE, "CAND")

        request_code = str(values.get("复评申请编号") or "").strip()
        if request_code and find_by_code("review_request", request_code) is None:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：复评申请「{request_code}」未找到]").strip()
        return super()._create_entry(values)

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "批准候选":
            if entry.get("status") != "待批准":
                return None, "只有待批准的候选才能批准"
            request = find_by_code("review_request", entry.get("复评申请编号", ""))
            if request is None or request.get("status") != "已确认":
                return None, "复评申请未核准，不能批准候选"
        return super()._run_action(entry_id, action, remark)
