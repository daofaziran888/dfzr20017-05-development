"""复评申请领域服务：濒危评估复评的受理与今日派单生成。

派单规则：现场只有一组取样人员，一次生成只发出一张当日可执行的出勤单，
其余有效批准回到待排班；同一申请同一天重复提交不会再次派单。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    FIELD_CREW_NAME,
    find_by_code,
    get_dispatches_for_request,
    get_usable_candidates,
    next_code,
    today_str,
)


class ReviewRequestService(BaseModuleService):
    MODULE = "review_request"
    ENTITY = "复评申请"
    OPERATION_TERM = "核准复评"
    ACTION_HOLD = None
    LIST_FIELDS = ["复评项目", "原评估编号", "申请理由", "申请日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["复评项目", "原评估编号", "申请理由"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "核准复评": "已确认", "生成今日派单": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        if not str(values.get("登记编号") or "").strip():
            values["登记编号"] = next_code(self.MODULE, "REVQ")
        if not str(values.get("申请日期") or "").strip():
            values["申请日期"] = today_str()

        assessment_code = str(values.get("原评估编号") or "").strip()
        if assessment_code and find_by_code("endangerment", assessment_code) is None:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：原评估编号「{assessment_code}」未在濒危评估中找到]").strip()
        return super()._create_entry(values)

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "核准复评" and entry.get("status") != "待确认":
            return None, "复评申请须先提交确认，才能核准复评"
        return super()._run_action(entry_id, action, remark)

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "生成今日派单":
            return self._generate_today_dispatch(entry_id)
        return super().run_action(entry_id, action, remark)

    def _generate_today_dispatch(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """按有效批准各自的取样用途生成一张当日出勤单，其余候选回待排班。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "已确认":
            return None, "复评申请未核准，不能生成今日派单"

        request_code = entry.get("登记编号", "")
        today = today_str()
        # 幂等：同一申请今日已派单，重复提交不再派
        todays = [d for d in get_dispatches_for_request(request_code)
                  if d.get("出勤日期") == today]
        if todays:
            dispatched = todays[0]
            return entry, (f"今日已生成出勤单{dispatched.get('登记编号')}"
                           f"（{dispatched.get('目的库房')}），重复提交未再派单")

        usable = get_usable_candidates(request_code)
        if not usable:
            return None, "没有可调度的取样候选批准，无法生成今日派单"

        chosen, rest = usable[0], usable[1:]
        dispatch_code = next_code("dispatch", "DISP")
        with store.edit("dispatch"):
            rows = store.rows("dispatch")
            rows.append({
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "复评申请编号": request_code,
                "目的库房": chosen.get("候选库房", ""),
                "取样用途": chosen.get("取样用途", ""),
                "出勤日期": today,
                "现场班组": FIELD_CREW_NAME,
                "登记编号": dispatch_code,
                "负责人": entry.get("负责人", ""),
                "生效版本": "",
                "备注说明": f"[来源候选：{chosen.get('登记编号')}@{chosen.get('候选库房')}]",
                "status": "生效",
                "pending": True,
                "abnormal": False,
            })

        rest_codes = {row.get("登记编号") for row in rest}
        with store.edit("sampling_candidate"):
            for row in store.rows("sampling_candidate"):
                if row.get("登记编号") == chosen.get("登记编号"):
                    row["status"] = "已派单"
                    row["pending"] = True
                    row["备注说明"] = ((row.get("备注说明") or "") +
                                       f"[已派单：{dispatch_code}@{today}]").strip()
                elif row.get("登记编号") in rest_codes:
                    row["status"] = "待排班"
                    row["pending"] = True
                    row["备注说明"] = ((row.get("备注说明") or "") +
                                       f"[待排班：{FIELD_CREW_NAME}{today}已派往"
                                       f"{chosen.get('候选库房')}]").strip()

        return entry, (f"已生成今日出勤单{dispatch_code}：{chosen.get('候选库房')}"
                       f"（{chosen.get('取样用途')}），其余候选已回待排班")
