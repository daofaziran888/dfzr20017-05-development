"""濒危评估领域服务：评定非遗项目濒危等级，联动经费优先级，可发起复评。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    ENDANGER_LEVELS,
    ENDANGER_FUNDING_MULTIPLIER,
    get_active_request_for_assessment,
    get_heritage_item_names,
    next_code,
    today_str,
)


class EndangermentService(BaseModuleService):
    MODULE = "endangerment"
    ENTITY = "评估档案"
    OPERATION_TERM = "评定等级"
    ACTION_HOLD = None
    LIST_FIELDS = ["评估项目", "濒危等级", "评估依据", "评估日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["评估项目", "濒危等级", "评估依据"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"评定等级": "已确认", "提交确认": "待确认", "发起复评": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 校验濒危等级
        level = values.get("濒危等级", "")
        if level not in ENDANGER_LEVELS:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：濒危等级「{level}」不在标准等级列表中]").strip()
            if level:
                values["濒危等级"] = "关注"

        # 关联项目校验
        project = values.get("评估项目", "")
        if project and project not in get_heritage_item_names():
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：「{project}」未在已确认非遗项目中找到]").strip()

        # 附加经费优先级信息
        if level in ENDANGER_FUNDING_MULTIPLIER:
            multiplier = ENDANGER_FUNDING_MULTIPLIER[level]
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[经费优先级：{level}档，拨款倍率{multiplier}x]").strip()

        return super()._create_entry(values)

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "发起复评":
            return self._launch_review(entry_id)
        return super().run_action(entry_id, action, remark)

    def _launch_review(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """对已确认的评估发起复评：登记复评申请，后续用备审证据册办理现场取样。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "已确认":
            return None, "评估档案未确认，不能发起复评"

        assessment_code = entry.get("登记编号", "")
        existing = get_active_request_for_assessment(assessment_code)
        if existing is not None:
            return entry, f"已存在复评申请{existing.get('登记编号')}，未重复发起"

        request_code = next_code("review_request", "REVQ")
        with store.edit("review_request"):
            rows = store.rows("review_request")
            rows.append({
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "复评项目": entry.get("评估项目", ""),
                "原评估编号": assessment_code,
                "申请理由": f"对{entry.get('评估项目')}的{entry.get('濒危等级')}评估发起复评",
                "申请日期": today_str(),
                "登记编号": request_code,
                "负责人": entry.get("负责人", ""),
                "生效版本": "",
                "备注说明": f"[来源评估：{assessment_code}]",
                "status": "草稿",
                "pending": True,
                "abnormal": False,
            })
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["备注说明"] = ((current.get("备注说明") or "") +
                                   f"[已发起复评：{request_code}]").strip()

        return store.find(self.MODULE, entry_id), (
            f"已发起复评，复评申请{request_code}已登记，核准后可用备审证据册办理现场取样")

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        result = super()._run_action(entry_id, action, remark)
        if result[0] is not None and action == "评定等级":
            entry = result[0]
            level = entry.get("濒危等级", "")
            multiplier = ENDANGER_FUNDING_MULTIPLIER.get(level, 1.0)
            if multiplier >= 3.0:
                entry["备注说明"] = ((entry.get("备注说明") or "") +
                                       "[紧急：该项目濒危等级较高，建议优先拨付专项经费]").strip()
        return result
