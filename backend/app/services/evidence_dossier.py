"""备审证据册领域服务：评审专家提交评审前核对调查发现与当前所用评估。

规则要点：
- 待确认的调查只展示为待核材料，已确认的调查编号才能入册供签署；
- 同次签署的濒危等级与调查编号必须来自能一起核对的同一轮材料，
  签署时若评估或调查发现已变更，须更正换册；更正后旧册仍可复阅；
- 签署中断后原回执仍可查询；证据的真实库房与来源派单必须一致。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    get_confirmed_request_for_project,
    get_current_assessment,
    get_project_surveys,
    next_code,
    next_dossier_round,
    survey_origin_dispatch,
    today_str,
)


class EvidenceDossierService(BaseModuleService):
    MODULE = "evidence_dossier"
    ENTITY = "证据册"
    OPERATION_TERM = "汇编成册"
    ACTION_HOLD = None
    LIST_FIELDS = ["评审项目", "评估编号", "濒危等级", "调查编号清单", "材料轮次", "签署专家", "登记编号", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["评审项目"]
    STATUS_ORDER = ["汇编中", "待签署", "签署中", "已签署", "签署中断", "已更正"]
    ACTION_RULES = {
        "汇编成册": "待签署",
        "开始签署": "签署中",
        "完成签署": "已签署",
        "中断签署": "签署中断",
        "更正换册": "已更正",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        if not str(values.get("登记编号") or "").strip():
            values["登记编号"] = next_code(self.MODULE, "DOSS")
        project = str(values.get("评审项目") or "").strip()
        if project and get_confirmed_request_for_project(project) is None:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：「{project}」暂无已核准的复评申请，汇编前请先完成复评核准]").strip()
        return super()._create_entry(values)

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        handlers = {
            "汇编成册": self._assemble,
            "开始签署": self._begin_sign,
            "完成签署": self._complete_sign,
            "中断签署": self._interrupt_sign,
            "更正换册": self._correct,
        }
        handler = handlers.get(action)
        if handler is None:
            return super().run_action(entry_id, action, remark)
        return handler(entry_id)

    @staticmethod
    def _latest_receipt(dossier_code: str, status: str | None = None) -> dict[str, Any] | None:
        rows = [r for r in store.rows("sign_receipt") if r.get("证据册编号") == dossier_code]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return max(rows, key=lambda r: r["id"], default=None)

    def _assemble(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """汇编成册：快照当前所用评估与已确认调查发现，待确认调查仅列为待核材料。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "汇编中":
            return None, "只有汇编中的证据册才能汇编成册"

        project = entry.get("评审项目", "")
        if get_confirmed_request_for_project(project) is None:
            return None, f"「{project}」没有已核准的复评申请，无法汇编证据册"
        assessment = get_current_assessment(project)
        if assessment is None:
            return None, f"「{project}」暂无已确认评估，无法汇编证据册"
        confirmed, pending = get_project_surveys(project)
        if not confirmed:
            return None, f"「{project}」暂无已确认调查发现，无法汇编证据册"

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["评估编号"] = assessment.get("登记编号", "")
            current["濒危等级"] = assessment.get("濒危等级", "")
            current["调查编号清单"] = ",".join(s.get("登记编号", "") for s in confirmed)
            current["材料轮次"] = next_dossier_round(project)
            provenance = "；".join(f"{s.get('登记编号')}@{s.get('调查地点', '')}" for s in confirmed)
            current["备注说明"] = ((current.get("备注说明") or "") + f"[出处：{provenance}]").strip()
            if pending:
                pending_desc = "、".join(f"{s.get('登记编号')}({s.get('status')})" for s in pending)
                current["备注说明"] = ((current.get("备注说明") or "") +
                                       f"[待核材料：{pending_desc}]").strip()
            current["status"] = "待签署"
            current["pending"] = True

        result = store.find(self.MODULE, entry_id)
        return result, (f"证据册已汇编（{result.get('材料轮次')}）：当前评估{assessment.get('登记编号')}"
                        f"（{assessment.get('濒危等级')}），已确认调查{len(confirmed)}份入册，"
                        f"待核材料{len(pending)}份仅展示")

    def _begin_sign(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """开始签署：开立签署回执，签署中断后原回执仍可查询。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") not in ("待签署", "签署中断"):
            return None, "只有待签署的证据册才能开始签署"
        expert = str(entry.get("签署专家") or "").strip()
        if not expert:
            return None, "请先登记签署专家再开始签署"

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["status"] = "签署中"
            current["pending"] = True

        receipt_code = next_code("sign_receipt", "RCPT")
        with store.edit("sign_receipt"):
            rows = store.rows("sign_receipt")
            rows.append({
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "证据册编号": entry.get("登记编号", ""),
                "签署专家": expert,
                "材料轮次": entry.get("材料轮次", ""),
                "签署时间": datetime.now().isoformat(timespec="seconds"),
                "登记编号": receipt_code,
                "负责人": entry.get("负责人", ""),
                "生效版本": "",
                "备注说明": f"[回执：{entry.get('登记编号')}开始签署]",
                "status": "签署中",
                "pending": True,
                "abnormal": False,
            })
        return store.find(self.MODULE, entry_id), f"已开始签署，回执{receipt_code}已开立"

    def _complete_sign(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """完成签署：等级与调查编号必须仍属于能一起核对的同一轮材料。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "签署中":
            return None, "证据册不在签署中，不能完成签署"

        project = entry.get("评审项目", "")
        assessment = get_current_assessment(project)
        if assessment is None or assessment.get("登记编号") != entry.get("评估编号"):
            return None, "当前所用评估已变更，与本轮材料不一致，请更正换册后重新签署"
        confirmed, _ = get_project_surveys(project)
        signed_codes = [c.strip() for c in str(entry.get("调查编号清单", "")).split(",") if c.strip()]
        if set(signed_codes) != {s.get("登记编号") for s in confirmed}:
            return None, "调查发现已变更，与本轮材料不一致，请更正换册后重新签署"
        for survey in confirmed:
            origin = survey_origin_dispatch(survey)
            if origin is not None and origin.get("目的库房") != survey.get("调查地点"):
                return None, (f"证据{survey.get('登记编号')}的真实库房与来源派单不符，"
                              f"不能签署")

        dossier_code = entry.get("登记编号", "")
        receipt = self._latest_receipt(dossier_code, status="签署中")
        if receipt is None:
            return None, "未找到进行中的签署回执，无法完成签署"

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["status"] = "已签署"
            current["pending"] = False
            current["备注说明"] = ((current.get("备注说明") or "") +
                                   f"[已签署：{current.get('签署专家')}@{today_str()}]").strip()
        with store.edit("sign_receipt"):
            target = self._latest_receipt(dossier_code, status="签署中")
            if target is not None:
                target["status"] = "已签署"
                target["pending"] = False

        return store.find(self.MODULE, entry_id), (
            f"证据册{dossier_code}已签署（{entry.get('材料轮次')}）："
            f"等级{entry.get('濒危等级')}与{len(signed_codes)}份调查编号来自同一轮材料")

    def _interrupt_sign(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """中断签署：回执转为已中断，原回执仍可查询。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "签署中":
            return None, "证据册不在签署中，不能中断签署"

        dossier_code = entry.get("登记编号", "")
        receipt = self._latest_receipt(dossier_code, status="签署中")
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["status"] = "签署中断"
            current["pending"] = True
        if receipt is not None:
            with store.edit("sign_receipt"):
                target = self._latest_receipt(dossier_code, status="签署中")
                if target is not None:
                    target["status"] = "已中断"
                    target["pending"] = False
        receipt_code = (receipt or {}).get("登记编号", "")
        return store.find(self.MODULE, entry_id), f"签署已中断，原回执{receipt_code}仍可查询"

    def _correct(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """更正换册：旧册保留可复阅，进行中的回执随册中断。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已签署":
            return None, "已签署的证据册不能更正，可另行登记新册"
        if entry.get("status") not in ("待签署", "签署中", "签署中断"):
            return None, "只有待签署或签署中的证据册才能更正换册"

        dossier_code = entry.get("登记编号", "")
        was_signing = entry.get("status") == "签署中"
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            current["status"] = "已更正"
            current["pending"] = False
        if was_signing:
            with store.edit("sign_receipt"):
                target = self._latest_receipt(dossier_code, status="签署中")
                if target is not None:
                    target["status"] = "已中断"
                    target["pending"] = False
                    target["备注说明"] = ((target.get("备注说明") or "") + "[随册更正]").strip()
        return store.find(self.MODULE, entry_id), "证据册已更正，旧册仍可复阅；请登记新册重新汇编"
