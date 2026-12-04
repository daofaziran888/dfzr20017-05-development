"""出勤派单领域服务：当日可执行的现场取样出勤单。

出勤单只能由复评申请「生成今日派单」产生。现场组只可按照生效派单去对应
库房；填报证据时核对真实库房与证据编号，不能用其他库房的结果顶替复核。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import find_by_code, parse_tag, today_str


class DispatchService(BaseModuleService):
    MODULE = "dispatch"
    ENTITY = "出勤单"
    OPERATION_TERM = "执行出勤"
    ACTION_HOLD = None
    LIST_FIELDS = ["复评申请编号", "目的库房", "取样用途", "出勤日期", "现场班组", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["复评申请编号", "目的库房", "取样用途"]
    STATUS_ORDER = ["生效", "已执行", "已撤回"]
    ACTION_RULES = {"执行出勤": "已执行", "填报证据": "已执行", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return None, ["出勤单由复评申请「生成今日派单」产生，不接受直接登记"]

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "执行出勤":
            return self._execute(entry_id)
        if action == "填报证据":
            return self._attach_evidence(entry_id, remark)
        return super().run_action(entry_id, action, remark)

    def _execute(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """现场组按生效派单出勤，对应候选转为已完成。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "生效":
            return None, "只有生效的出勤单才能执行出勤"
        if entry.get("出勤日期") != today_str():
            return None, "出勤单非当日可执行，不能跨日出勤"

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["status"] = "已执行"
            current["pending"] = True

        candidate_code = (parse_tag(entry.get("备注说明") or "", "来源候选") or "").split("@")[0].strip()
        with store.edit("sampling_candidate"):
            candidate = find_by_code("sampling_candidate", candidate_code)
            if candidate is not None and candidate.get("status") == "已派单":
                candidate["status"] = "已完成"
                candidate["pending"] = False
                candidate["备注说明"] = ((candidate.get("备注说明") or "") +
                                         f"[已完成：{entry.get('登记编号')}]").strip()

        return store.find(self.MODULE, entry_id), (
            f"{entry.get('现场班组')}已按出勤单{entry.get('登记编号')}"
            f"前往{entry.get('目的库房')}执行取样")

    def _attach_evidence(
        self, entry_id: int, remark: str | None
    ) -> tuple[dict[str, Any] | None, str]:
        """填报取样证据：核对真实库房与证据编号，维持两处材料各自出处。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "已执行":
            return None, "请先执行出勤，再填报取样证据"

        evidence_code = (remark or "").strip()
        if not evidence_code:
            return None, "缺少证据编号，无法填报"
        survey = find_by_code("survey", evidence_code)
        if survey is None:
            return None, f"证据编号「{evidence_code}」未在田野调查中找到"

        request = find_by_code("review_request", entry.get("复评申请编号", ""))
        project = (request or {}).get("复评项目", "")
        if project and survey.get("调查对象") != project:
            return None, (f"证据{evidence_code}的调查对象「{survey.get('调查对象')}」"
                          f"与复评项目「{project}」不符")

        warehouse = entry.get("目的库房", "")
        if survey.get("调查地点") != warehouse:
            return None, (f"证据{evidence_code}出自{survey.get('调查地点')}，"
                          f"与出勤单目的库房{warehouse}不符："
                          f"不能用{survey.get('调查地点')}结果替{warehouse}的复核")

        dispatch_code = entry.get("登记编号", "")
        if f"[证据：{evidence_code}@" in (entry.get("备注说明") or ""):
            return entry, f"证据{evidence_code}已填报，未重复登记"

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["备注说明"] = ((current.get("备注说明") or "") +
                                   f"[证据：{evidence_code}@{warehouse}]").strip()
        with store.edit("survey"):
            target = find_by_code("survey", evidence_code)
            if target is not None and "来源派单" not in (target.get("备注说明") or ""):
                target["备注说明"] = ((target.get("备注说明") or "") +
                                      f"[来源派单：{dispatch_code}@{warehouse}]").strip()

        return store.find(self.MODULE, entry_id), (
            f"证据{evidence_code}已核对真实库房{warehouse}，出处已登记")
