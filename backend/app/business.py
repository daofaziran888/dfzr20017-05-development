"""跨模块业务规则引擎：所有模块间的联动校验、工作流约束和聚合逻辑。"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.store import store

# ---- 濒危等级映射 ----
ENDANGER_LEVELS = ["安全", "关注", "濒危", "严重濒危", "已消失"]
ENDANGER_FUNDING_MULTIPLIER = {
    "安全": 1.0,
    "关注": 1.5,
    "濒危": 3.0,
    "严重濒危": 5.0,
    "已消失": 10.0,
}
BASE_FUNDING = 100000  # 基础拨款额度（元）

# ---- 传承人级别 ----
INHERITOR_LEVELS = ["县级", "市级", "省级", "国家级", "世界级"]
LEVEL_TRAINING_QUOTA = {
    "县级": 2,
    "市级": 5,
    "省级": 10,
    "国家级": 15,
    "世界级": 20,
}


def get_heritage_item_names() -> list[str]:
    """获取所有已确认的非遗项目名称列表，供前端下拉框参考。"""
    rows = store.rows("heritage_item")
    return list({r.get("项目名称", "") for r in rows if r.get("status") == "已确认" and r.get("项目名称")})


def get_confirmed_inheritors() -> list[dict[str, Any]]:
    """获取所有已确认传承人。"""
    return [r for r in store.rows("inheritor") if r.get("status") == "已确认"]


def get_inheritor_names() -> list[str]:
    """获取已确认传承人姓名列表。"""
    return [r.get("姓名", "") for r in get_confirmed_inheritors() if r.get("姓名")]


def get_workshop_names() -> list[str]:
    """获取已确认传习所名称列表。"""
    return [r.get("场所名称", "") for r in store.rows("workshop")
            if r.get("status") == "已确认" and r.get("场所名称")]


def get_document_titles() -> list[str]:
    """获取已确认文献标题列表。"""
    return [r.get("文献标题", "") for r in store.rows("documentation")
            if r.get("status") == "已确认" and r.get("文献标题")]


# ---- 跨模块校验规则 ----

def validate_heritage_item_for_inheritor(project_name: str) -> str | None:
    """传承人认定时：必须关联到已确认的非遗项目。"""
    items = get_heritage_item_names()
    if project_name not in items:
        return f"「{project_name}」未在已确认的非遗项目中找到，请先在非遗项目模块录入并确认该项目"
    return None


def validate_inheritor_for_skill_record(inheritor_name: str) -> str | None:
    """技艺实录时：记录人必须是已确认的传承人。"""
    names = get_inheritor_names()
    if inheritor_name not in names:
        return f"「{inheritor_name}」未在传承人名录中找到，请先在传承人名录模块认定该传承人"
    return None


def validate_inheritor_for_training(master_name: str) -> str | None:
    """授徒登记时：师傅必须是已确认的传承人。"""
    inheritors = get_confirmed_inheritors()
    master = next((r for r in inheritors if r.get("姓名") == master_name), None)
    if not master:
        return f"「{master_name}」未在传承人名录中找到，请先在传承人名录模块认定该传承人"
    return None


def get_training_quota(master_name: str) -> int:
    """根据传承人级别获取授徒名额上限。"""
    inheritors = get_confirmed_inheritors()
    master = next((r for r in inheritors if r.get("姓名") == master_name), None)
    if not master:
        return 0
    level = master.get("认定级别", "县级")
    return LEVEL_TRAINING_QUOTA.get(level, 2)


def count_master_trainings(master_name: str) -> int:
    """统计某传承人当前的授徒记录数。"""
    return sum(1 for r in store.rows("training")
               if r.get("师傅姓名") == master_name and r.get("status") != "已撤回")


def validate_training_quota(master_name: str) -> str | None:
    """检查授徒名额是否已满。"""
    quota = get_training_quota(master_name)
    current = count_master_trainings(master_name)
    if current >= quota:
        return f"「{master_name}」当前授徒名额已满（上限{quota}人），无法继续登记"
    return None


def validate_workshop_for_training(workshop_name: str) -> str | None:
    """授徒登记时：可关联到传习所。"""
    names = get_workshop_names()
    if workshop_name and workshop_name not in names:
        return f"「{workshop_name}」未在已确认传习所中找到"
    return None


def validate_survey_for_endangerment(survey_object: str) -> str | None:
    """濒危评估时：评估对象应在田野调查中有记录。"""
    survey_objects = [r.get("调查对象", "") for r in store.rows("survey")
                      if r.get("status") == "已确认" and r.get("调查对象")]
    if survey_object not in survey_objects:
        return f"「{survey_object}」未在已确认的田野调查中找到，建议先进行田野调查"
    return None


def get_endangerment_level(project_name: str) -> str | None:
    """获取项目的濒危等级。"""
    assessments = [r for r in store.rows("endangerment")
                   if r.get("评估项目") == project_name and r.get("status") == "已确认"]
    if not assessments:
        return None
    levels = [a.get("濒危等级", "") for a in assessments]
    # 返回最高等级
    for level in reversed(ENDANGER_LEVELS):
        if level in levels:
            return level
    return levels[0] if levels else None


def calculate_funding_priority(project_name: str) -> dict[str, Any]:
    """根据濒危等级计算拨款优先级和推荐金额。"""
    level = get_endangerment_level(project_name)
    multiplier = ENDANGER_FUNDING_MULTIPLIER.get(level, 1.0) if level else 1.0
    recommended = BASE_FUNDING * multiplier
    return {
        "project": project_name,
        "endanger_level": level or "未评估",
        "priority": "高" if multiplier >= 3.0 else "中" if multiplier >= 1.5 else "低",
        "recommended_funding": recommended,
        "multiplier": multiplier,
    }


def validate_documentation_for_digital_archive(source_file: str) -> str | None:
    """数字档案提交时：源文件应对应已确认的文献档案。"""
    docs = get_document_titles()
    if source_file and source_file not in docs:
        return f"「{source_file}」未在已确认文献档案中找到，请先在文献档案模块编目入库"
    return None


def validate_documentation_for_restoration(restore_target: str) -> str | None:
    """修复保护时：修复对象应对应已确认的文献条目。"""
    docs = get_document_titles()
    if restore_target and restore_target not in docs:
        return f"「{restore_target}」未在已确认文献档案中找到"
    return None


def get_products_for_cooperation(product_name: str) -> list[dict[str, Any]]:
    """合作交流时：确认关联的文创产品。"""
    return [r for r in store.rows("product_dev")
            if r.get("产品名称") == product_name and r.get("status") == "已确认"]


def get_cooperations_for_rights(cooperation_partner: str) -> list[dict[str, Any]]:
    """知识产权登记时：确认关联的合作协议。"""
    return [r for r in store.rows("cooperation")
            if r.get("合作方") == cooperation_partner and r.get("status") == "已确认"]


# ---- 年度报告聚合 ----

def aggregate_annual_data(year: str) -> dict[str, Any]:
    """聚合所有模块数据生成年度报告概览。"""
    modules = [
        "heritage_item", "inheritor", "skill_record", "workshop",
        "training", "exhibition", "survey", "endangerment", "funding",
        "audit", "documentation", "restoration", "product_dev",
        "festival", "digital_archive", "cooperation", "rights",
    ]
    summary = {}
    total_confirmed = 0
    total_funding = 0.0
    endangered_count = 0

    for mod in modules:
        rows = store.rows(mod)
        confirmed = [r for r in rows if r.get("status") == "已确认"]
        total_confirmed += len(confirmed)
        summary[mod] = {
            "total": len(rows),
            "confirmed": len(confirmed),
            "pending": sum(1 for r in rows if r.get("pending")),
        }

    # 资金统计
    funding_rows = store.rows("funding")
    for r in funding_rows:
        if r.get("status") == "已确认":
            amt = r.get("拨付金额", 0)
            if isinstance(amt, (int, float)):
                total_funding += float(amt)

    # 濒危统计
    endanger_rows = store.rows("endangerment")
    for r in endanger_rows:
        if r.get("status") == "已确认" and r.get("濒危等级") in ("濒危", "严重濒危", "已消失"):
            endangered_count += 1

    return {
        "report_year": year,
        "total_modules": len(modules),
        "total_confirmed_records": total_confirmed,
        "total_funding": total_funding,
        "endangered_items": endangered_count,
        "module_summary": summary,
    }


# ---- 修复触发规则 ----

def check_survey_triggers_restoration(survey_findings: str) -> bool:
    """田野调查发现病害相关内容时，触发修复建议。"""
    triggers = ["病害", "破损", "虫蛀", "霉变", "风化", "褪色", "开裂", "脱落", "腐朽"]
    return any(t in survey_findings for t in triggers)


def get_restoration_recommendations() -> list[dict[str, Any]]:
    """从田野调查中提取需要修复的建议列表。"""
    surveys = [r for r in store.rows("survey")
               if r.get("status") == "已确认"]
    recommendations = []
    for s in surveys:
        findings = s.get("发现内容", "")
        if check_survey_triggers_restoration(findings):
            # 检查是否已有修复记录
            existing = any(
                r.get("修复对象") == s.get("调查对象") and r.get("status") == "已确认"
                for r in store.rows("restoration")
            )
            if not existing:
                recommendations.append({
                    "survey_id": s.get("id"),
                    "target": s.get("调查对象"),
                    "location": s.get("调查地点"),
                    "findings": findings,
                    "suggested_action": "建议启动修复保护",
                })
    return recommendations


# ---- 备审证据册工作流（复评 → 派单 → 取样 → 汇编 → 签署）----

# 现场只有一组取样人员，当天只能执行一张出勤单
FIELD_CREW_NAME = "现场一组"

# 取样候选在派单时可被调度的状态
CANDIDATE_USABLE_STATUSES = ("已批准", "待排班")


def today_str() -> str:
    """当前日期（ISO）。集中一处，便于测试替换。"""
    return date.today().isoformat()


def next_code(module: str, prefix: str) -> str:
    """按模块内已有登记编号生成下一个编号，如 REVQ-0001。"""
    best = 0
    for row in store.rows(module):
        code = str(row.get("登记编号", ""))
        match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", code)
        if match:
            best = max(best, int(match.group(1)))
    return f"{prefix}-{best + 1:04d}"


def find_by_code(module: str, code: str) -> dict[str, Any] | None:
    """按登记编号查找记录。"""
    code = (code or "").strip()
    if not code:
        return None
    return next((r for r in store.rows(module) if r.get("登记编号") == code), None)


def parse_tag(text: str, tag: str) -> str | None:
    """从备注说明中解析 [标签：内容] 形式的出处标记。"""
    match = re.search(rf"\[{re.escape(tag)}：([^\]]+)\]", text or "")
    return match.group(1).strip() if match else None


def get_active_request_for_assessment(assessment_code: str) -> dict[str, Any] | None:
    """某评估档案当前在办（未撤回）的复评申请。"""
    return next(
        (r for r in store.rows("review_request")
         if r.get("原评估编号") == assessment_code and r.get("status") != "已撤回"),
        None,
    )


def get_confirmed_request_for_project(project: str) -> dict[str, Any] | None:
    """项目最近一份已确认的复评申请。"""
    requests = [r for r in store.rows("review_request")
                if r.get("复评项目") == project and r.get("status") == "已确认"]
    return max(requests, key=lambda r: r["id"], default=None)


def get_current_assessment(project: str) -> dict[str, Any] | None:
    """项目当前所用评估：最新一份已确认的濒危评估档案。"""
    assessments = [r for r in store.rows("endangerment")
                   if r.get("评估项目") == project and r.get("status") == "已确认"]
    return max(assessments, key=lambda r: r["id"], default=None)


def get_project_surveys(project: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """项目的调查发现，按（已确认，待核）分组；待核含草稿与待确认。"""
    rows = [r for r in store.rows("survey") if r.get("调查对象") == project]
    confirmed = sorted((r for r in rows if r.get("status") == "已确认"), key=lambda r: r["id"])
    pending = sorted((r for r in rows if r.get("status") in ("草稿", "待确认")),
                     key=lambda r: r["id"])
    return confirmed, pending


def get_usable_candidates(request_code: str) -> list[dict[str, Any]]:
    """复评申请下仍可调度现场组的取样候选（已批准或待排班），按登记先后排序。"""
    rows = [r for r in store.rows("sampling_candidate")
            if r.get("复评申请编号") == request_code
            and r.get("status") in CANDIDATE_USABLE_STATUSES]
    return sorted(rows, key=lambda r: r["id"])


def get_dispatches_for_request(request_code: str) -> list[dict[str, Any]]:
    """复评申请名下未撤回的出勤单。"""
    return sorted(
        (r for r in store.rows("dispatch")
         if r.get("复评申请编号") == request_code and r.get("status") != "已撤回"),
        key=lambda r: r["id"],
    )


def get_signed_dossiers(project: str) -> list[dict[str, Any]]:
    """项目已签署的备审证据册。"""
    return sorted(
        (r for r in store.rows("evidence_dossier")
         if r.get("评审项目") == project and r.get("status") == "已签署"),
        key=lambda r: r["id"],
    )


def get_project_dossiers(project: str) -> list[dict[str, Any]]:
    """项目全部备审证据册（含已更正旧册，旧册仍可复阅）。"""
    return sorted(
        (r for r in store.rows("evidence_dossier") if r.get("评审项目") == project),
        key=lambda r: r["id"],
    )


def next_dossier_round(project: str) -> str:
    """项目证据册的下一个材料轮次。"""
    best = 0
    for row in get_project_dossiers(project):
        match = re.fullmatch(r"第(\d+)轮", str(row.get("材料轮次", "")))
        if match:
            best = max(best, int(match.group(1)))
    return f"第{best + 1}轮"


def survey_origin_dispatch(survey: dict[str, Any]) -> dict[str, Any] | None:
    """调查报告的来源派单（取样产出时由填报证据写入出处）。"""
    code = parse_tag(str(survey.get("备注说明", "")), "来源派单")
    if not code:
        return None
    code = code.split("@")[0].strip()
    return find_by_code("dispatch", code)


def dossier_view(dossier_id: int) -> dict[str, Any] | None:
    """备审视图：展开证据册的评估、调查发现、待核材料、出勤单与签署回执。"""
    dossier = next((r for r in store.rows("evidence_dossier") if r["id"] == dossier_id), None)
    if dossier is None:
        return None
    project = dossier.get("评审项目", "")

    assessment = find_by_code("endangerment", dossier.get("评估编号", ""))
    confirmed, pending = get_project_surveys(project)
    signed_codes = [c for c in str(dossier.get("调查编号清单", "")).split(",") if c.strip()]

    def survey_card(row: dict[str, Any], signed: bool) -> dict[str, Any]:
        origin = survey_origin_dispatch(row)
        return {
            "调查编号": row.get("登记编号", ""),
            "调查地点": row.get("调查地点", ""),
            "发现内容": row.get("发现内容", ""),
            "调查日期": row.get("调查日期", ""),
            "状态": row.get("status", ""),
            "已入册": signed,
            "来源派单": (origin or {}).get("登记编号", "") or "历史材料",
        }

    confirmed_by_code = {r.get("登记编号"): r for r in confirmed}
    evidence = [survey_card(confirmed_by_code[c], True) for c in signed_codes
                if c in confirmed_by_code]
    evidence += [survey_card(r, False) for r in confirmed
                 if r.get("登记编号") not in signed_codes]

    request = get_confirmed_request_for_project(project)
    dispatches = get_dispatches_for_request(request["登记编号"]) if request else []
    receipts = sorted(
        (r for r in store.rows("sign_receipt")
         if r.get("证据册编号") == dossier.get("登记编号")),
        key=lambda r: r["id"],
    )
    return {
        "证据册": dossier,
        "当前评估": assessment,
        "调查发现": evidence,
        "待核材料": [survey_card(r, False) for r in pending],
        "复评申请": request,
        "出勤单": dispatches,
        "签署回执": receipts,
    }