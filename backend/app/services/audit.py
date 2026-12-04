"""专家评审领域服务：评审项目申请，审核经费和濒危评估。

项目已建立备审证据册的，专家提交评审前须先完成证据册签署，
评审意见登记时附带已签署证据册的出处，便于展开证据来源。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    get_endangerment_level,
    get_heritage_item_names,
    get_project_dossiers,
    get_signed_dossiers,
)


class AuditService(BaseModuleService):
    MODULE = "audit"
    ENTITY = "评审意见"
    OPERATION_TERM = "提交评审"
    ACTION_HOLD = None
    LIST_FIELDS = ["评审项目", "评审专家", "评审结论", "评审日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["评审项目", "评审专家", "评审结论"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交评审": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        project = values.get("评审项目", "")
        if project and project not in get_heritage_item_names():
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：「{project}」未在已确认非遗项目中找到]").strip()

        # 附带濒危信息辅助评审
        level = get_endangerment_level(project)
        if level:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[评审参考：该项目濒危等级为{level}]").strip()

        # 附带已签署证据册出处，便于展开证据来源
        signed = get_signed_dossiers(project)
        if signed:
            latest = signed[-1]
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[备审证据册：{latest.get('登记编号')}"
                                   f"（{latest.get('材料轮次')}，已签署，"
                                   f"调查{latest.get('调查编号清单')}）]").strip()

        return super()._create_entry(values)

    def _run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "提交评审":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            project = entry.get("评审项目", "")
            dossiers = get_project_dossiers(project)
            if dossiers and not any(d.get("status") == "已签署" for d in dossiers):
                return None, f"「{project}」已建立备审证据册，需先完成证据册签署再提交评审"
        result = super()._run_action(entry_id, action, remark)
        if result[0] is not None and action == "提交评审":
            project = result[0].get("评审项目", "")
            signed = get_signed_dossiers(project)
            if signed:
                latest = signed[-1]
                result[0]["备注说明"] = ((result[0].get("备注说明") or "") +
                                         f"[已核对备审证据册：{latest.get('登记编号')}"
                                         f"（{latest.get('材料轮次')}）]").strip()
        return result
