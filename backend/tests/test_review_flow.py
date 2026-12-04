"""备审证据册工作流测试：复评 → 派单 → 取样 → 汇编 → 签署 → 评审办结。

种子数据已备好场景：古籍善本（HERI-0004）有当前所用评估 ENDA-0004（濒危，已确认）、
旧调查 SURV-0004（东库，见虫蛀，已确认）、新复核 SURV-0005（西库，未见虫蛀，已确认）、
待核材料 SURV-0006（待确认）、已核准复评申请 REVQ-0001、东库 CAND-0001 与
西库 CAND-0002 两项已批准的取样候选。
"""
from __future__ import annotations

import pytest


# ---- 工具 ----

def _service(module: str):
    from app.services import service_for
    svc = service_for(module)
    assert svc is not None
    return svc


def _find(module: str, code: str):
    from app.business import find_by_code
    row = find_by_code(module, code)
    assert row is not None, f"{module} 缺少 {code}"
    return row


@pytest.fixture
def set_today(monkeypatch):
    """替换派单与出勤使用的“今天”。"""
    def _set(day: str):
        monkeypatch.setattr("app.services.review_request.today_str", lambda: day)
        monkeypatch.setattr("app.services.dispatch.today_str", lambda: day)
    return _set


# ---- 派单规则 ----

def test_generate_dispatch_picks_one_and_parks_the_other():
    """两项有效批准同时可用时，只发一张当日出勤单，另一项回到待排班。"""
    svc = _service("review_request")
    request = _find("review_request", "REVQ-0001")

    entry, message = svc.run_action(request["id"], "生成今日派单")
    assert entry is not None
    assert "已生成今日出勤单" in message

    from app.business import get_dispatches_for_request
    dispatches = get_dispatches_for_request("REVQ-0001")
    assert len(dispatches) == 1
    dispatch = dispatches[0]
    assert dispatch["目的库房"] == "东库"  # 按登记先后调度
    assert dispatch["取样用途"] == "核验虫蛀范围"  # 按批准各自的取样用途
    assert dispatch["status"] == "生效"
    assert dispatch["现场班组"] == "现场一组"

    assert _find("sampling_candidate", "CAND-0001")["status"] == "已派单"
    assert _find("sampling_candidate", "CAND-0002")["status"] == "待排班"


def test_generate_dispatch_is_idempotent_same_day():
    """重复提交不会再派一次。"""
    svc = _service("review_request")
    request = _find("review_request", "REVQ-0001")

    svc.run_action(request["id"], "生成今日派单")
    entry, message = svc.run_action(request["id"], "生成今日派单")
    assert entry is not None
    assert "重复提交未再派单" in message

    from app.business import get_dispatches_for_request
    assert len(get_dispatches_for_request("REVQ-0001")) == 1


def test_generate_dispatch_next_day_serves_waiting_candidate(set_today):
    """次日再派时，前一日回到待排班的候选可被调度。"""
    set_today("2026-12-04")
    svc = _service("review_request")
    request = _find("review_request", "REVQ-0001")

    svc.run_action(request["id"], "生成今日派单")
    set_today("2026-12-05")
    entry, message = svc.run_action(request["id"], "生成今日派单")
    assert "已生成今日出勤单" in message

    from app.business import get_dispatches_for_request
    dispatches = get_dispatches_for_request("REVQ-0001")
    assert len(dispatches) == 2
    assert dispatches[1]["目的库房"] == "西库"
    assert dispatches[1]["取样用途"] == "复核虫蛀情况"
    assert _find("sampling_candidate", "CAND-0002")["status"] == "已派单"


def test_generate_dispatch_requires_confirmed_request():
    """未核准的复评申请不能生成派单。"""
    svc = _service("review_request")
    entry, _ = svc.create_entry({
        "复评项目": "古籍善本", "原评估编号": "ENDA-0004", "申请理由": "补充复核",
    })
    result, message = svc.run_action(entry["id"], "生成今日派单")
    assert result is None
    assert "未核准" in message


def test_generate_dispatch_without_candidates():
    """没有有效批准时无法派单。"""
    svc = _service("review_request")
    entry, _ = svc.create_entry({
        "复评项目": "古籍善本", "原评估编号": "ENDA-0004", "申请理由": "补充复核",
    })
    svc.run_action(entry["id"], "提交确认")
    svc.run_action(entry["id"], "核准复评")
    result, message = svc.run_action(entry["id"], "生成今日派单")
    assert result is None
    assert "没有可调度的取样候选批准" in message


def test_approve_candidate_requires_confirmed_request():
    """评审组批准候选前，复评申请必须已核准。"""
    req = _service("review_request")
    request, _ = req.create_entry({
        "复评项目": "古籍善本", "原评估编号": "ENDA-0004", "申请理由": "补充复核",
    })
    svc = _service("sampling_candidate")
    candidate, _ = svc.create_entry({
        "复评申请编号": request["登记编号"], "候选库房": "南库", "取样用途": "补充取样",
        "批准轮次": "第2轮",
    })
    result, message = svc.run_action(candidate["id"], "批准候选")
    assert result is None
    assert "复评申请未核准" in message

    req.run_action(request["id"], "提交确认")
    req.run_action(request["id"], "核准复评")
    result, _ = svc.run_action(candidate["id"], "批准候选")
    assert result is not None
    assert result["status"] == "已批准"


# ---- 出勤与证据核对 ----

def _dispatched_dispatch():
    svc = _service("review_request")
    request = _find("review_request", "REVQ-0001")
    svc.run_action(request["id"], "生成今日派单")
    from app.business import get_dispatches_for_request
    return get_dispatches_for_request("REVQ-0001")[0]


def test_execute_dispatch_marks_candidate_done():
    svc = _service("dispatch")
    dispatch = _dispatched_dispatch()
    entry, message = svc.run_action(dispatch["id"], "执行出勤")
    assert entry is not None
    assert entry["status"] == "已执行"
    assert _find("sampling_candidate", "CAND-0001")["status"] == "已完成"


def test_execute_dispatch_only_on_the_day(set_today):
    """出勤单当日可执行，跨日不能出勤。"""
    set_today("2026-12-04")
    svc = _service("dispatch")
    dispatch = _dispatched_dispatch()
    set_today("2026-12-05")
    entry, message = svc.run_action(dispatch["id"], "执行出勤")
    assert entry is None
    assert "非当日可执行" in message


def test_attach_evidence_rejects_other_warehouse():
    """不能用东库结果替西库的复核，反之亦然：证据库房必须与派单一致。"""
    svc = _service("dispatch")
    dispatch = _dispatched_dispatch()  # 目的库房：东库
    svc.run_action(dispatch["id"], "执行出勤")
    # SURV-0005 出自西库，不能填报到东库的派单上
    entry, message = svc.run_action(dispatch["id"], "填报证据", "SURV-0005")
    assert entry is None
    assert "不能用西库结果替东库的复核" in message


def test_attach_evidence_records_provenance():
    """填报证据要核对真实库房与证据编号，两处材料各自维持出处。"""
    survey_svc = _service("survey")
    survey, _ = survey_svc.create_entry({
        "调查地点": "东库", "调查对象": "古籍善本",
        "发现内容": "现场取样：东库虫蛀范围确认", "调查日期": "2026-12-04",
        "登记编号": "SURV-0007",
    })

    svc = _service("dispatch")
    dispatch = _dispatched_dispatch()
    svc.run_action(dispatch["id"], "执行出勤")
    entry, message = svc.run_action(dispatch["id"], "填报证据", survey["登记编号"])
    assert entry is not None
    assert "已核对真实库房东库" in message

    updated = _find("dispatch", dispatch["登记编号"])
    assert f"[证据：{survey['登记编号']}@东库]" in updated["备注说明"]
    origin = _find("survey", survey["登记编号"])
    assert f"[来源派单：{dispatch['登记编号']}@东库]" in origin["备注说明"]

    # 重复填报同一证据不会重复登记
    entry, message = svc.run_action(dispatch["id"], "填报证据", survey["登记编号"])
    assert "未重复登记" in message


def test_attach_evidence_rejects_unknown_code():
    svc = _service("dispatch")
    dispatch = _dispatched_dispatch()
    svc.run_action(dispatch["id"], "执行出勤")
    entry, message = svc.run_action(dispatch["id"], "填报证据", "SURV-9999")
    assert entry is None
    assert "未在田野调查中找到" in message


# ---- 证据册汇编与签署 ----

def _assembled_dossier(expert: str = "王专家"):
    svc = _service("evidence_dossier")
    dossier, missing = svc.create_entry({"评审项目": "古籍善本", "签署专家": expert})
    assert not missing
    entry, message = svc.run_action(dossier["id"], "汇编成册")
    assert entry is not None, message
    return entry


def test_assemble_dossier_only_takes_confirmed_surveys():
    """待确认的调查只展示为待核材料，已确认的调查编号才能入册。"""
    dossier = _assembled_dossier()
    assert dossier["status"] == "待签署"
    assert dossier["评估编号"] == "ENDA-0004"
    assert dossier["濒危等级"] == "濒危"
    assert dossier["材料轮次"] == "第1轮"
    assert dossier["调查编号清单"] == "SURV-0004,SURV-0005"
    assert "SURV-0006" not in dossier["调查编号清单"]
    # 待核材料仅展示，两处材料各自维持出处
    assert "[待核材料：SURV-0006(待确认)]" in dossier["备注说明"]
    assert "SURV-0004@东库" in dossier["备注说明"]
    assert "SURV-0005@西库" in dossier["备注说明"]


def test_assemble_dossier_requires_confirmed_request():
    svc = _service("evidence_dossier")
    dossier, _ = svc.create_entry({"评审项目": "非遗项目样例3", "签署专家": "王专家"})
    entry, message = svc.run_action(dossier["id"], "汇编成册")
    assert entry is None
    assert "没有已核准的复评申请" in message


def test_sign_flow_and_interrupted_receipt_stays_queryable():
    """签署中断后原回执仍可查询，可再次签署直至完成。"""
    svc = _service("evidence_dossier")
    dossier = _assembled_dossier()

    entry, message = svc.run_action(dossier["id"], "开始签署")
    assert "回执RCPT-0001已开立" in message
    assert entry["status"] == "签署中"

    entry, message = svc.run_action(dossier["id"], "中断签署")
    assert entry["status"] == "签署中断"
    assert "原回执RCPT-0001仍可查询" in message
    receipt = _find("sign_receipt", "RCPT-0001")
    assert receipt["status"] == "已中断"  # 原回执仍在，可查

    entry, message = svc.run_action(dossier["id"], "开始签署")
    assert "回执RCPT-0002已开立" in message
    entry, message = svc.run_action(dossier["id"], "完成签署")
    assert entry is not None
    assert entry["status"] == "已签署"
    assert "同一轮材料" in message
    assert _find("sign_receipt", "RCPT-0002")["status"] == "已签署"


def test_begin_sign_requires_expert():
    svc = _service("evidence_dossier")
    dossier, _ = svc.create_entry({"评审项目": "古籍善本"})
    svc.run_action(dossier["id"], "汇编成册")
    entry, message = svc.run_action(dossier["id"], "开始签署")
    assert entry is None
    assert "签署专家" in message


def test_complete_sign_rejects_changed_surveys_then_correct():
    """签署时材料必须仍属于同一轮；变更后须更正换册，旧册仍可复阅。"""
    svc = _service("evidence_dossier")
    dossier = _assembled_dossier()
    svc.run_action(dossier["id"], "开始签署")

    # 汇编后又有调查被确认，本轮材料已变
    survey_svc = _service("survey")
    survey_svc.run_action(6, "提交报告")  # SURV-0006 待确认 → 已确认

    entry, message = svc.run_action(dossier["id"], "完成签署")
    assert entry is None
    assert "与本轮材料不一致" in message

    entry, message = svc.run_action(dossier["id"], "更正换册")
    assert entry["status"] == "已更正"
    assert "旧册仍可复阅" in message
    # 旧册仍可复阅
    old = svc.get_entry(dossier["id"])
    assert old is not None and old["status"] == "已更正"
    assert old["调查编号清单"] == "SURV-0004,SURV-0005"

    # 新册汇编进入下一轮，包含新确认的调查
    new_dossier, _ = svc.create_entry({"评审项目": "古籍善本", "签署专家": "王专家"})
    entry, _ = svc.run_action(new_dossier["id"], "汇编成册")
    assert entry["材料轮次"] == "第2轮"
    assert entry["调查编号清单"] == "SURV-0004,SURV-0005,SURV-0006"
    svc.run_action(new_dossier["id"], "开始签署")
    entry, message = svc.run_action(new_dossier["id"], "完成签署")
    assert entry is not None and entry["status"] == "已签署"


def test_complete_sign_rejects_changed_assessment():
    """签署时当前所用评估发生变更，不能沿用旧轮材料签署。"""
    svc = _service("evidence_dossier")
    dossier = _assembled_dossier()
    svc.run_action(dossier["id"], "开始签署")

    endangerment = _service("endangerment")
    new_assessment, _ = endangerment.create_entry({
        "评估项目": "古籍善本", "濒危等级": "严重濒危",
        "评估依据": "虫蛀范围扩大", "评估日期": "2026-12-02",
    })
    endangerment.run_action(new_assessment["id"], "评定等级")

    entry, message = svc.run_action(dossier["id"], "完成签署")
    assert entry is None
    assert "当前所用评估已变更" in message


def test_signed_dossier_cannot_be_corrected():
    svc = _service("evidence_dossier")
    dossier = _assembled_dossier()
    svc.run_action(dossier["id"], "开始签署")
    svc.run_action(dossier["id"], "完成签署")
    entry, message = svc.run_action(dossier["id"], "更正换册")
    assert entry is None
    assert "已签署的证据册不能更正" in message


# ---- 复评发起与评审办结 ----

def test_launch_review_from_endangerment():
    """濒危评估发起复评后登记复评申请，重复发起不会重复登记。"""
    svc = _service("endangerment")
    assessment, _ = svc.create_entry({
        "评估项目": "非遗项目样例3", "濒危等级": "关注",
        "评估依据": "传承人群体缩小", "评估日期": "2026-12-01",
    })
    svc.run_action(assessment["id"], "评定等级")

    entry, message = svc.run_action(assessment["id"], "发起复评")
    assert entry is not None
    assert "已发起复评" in message
    request = _find("review_request", "REVQ-0002")
    assert request["复评项目"] == "非遗项目样例3"
    assert request["原评估编号"] == assessment["登记编号"]
    assert request["status"] == "草稿"

    entry, message = svc.run_action(assessment["id"], "发起复评")
    assert "未重复发起" in message


def test_launch_review_requires_confirmed_assessment():
    svc = _service("endangerment")
    assessment, _ = svc.create_entry({
        "评估项目": "非遗项目样例3", "濒危等级": "关注",
        "评估依据": "测试", "评估日期": "2026-12-01",
    })
    entry, message = svc.run_action(assessment["id"], "发起复评")
    assert entry is None
    assert "未确认" in message


def test_audit_submit_requires_signed_dossier():
    """已建立证据册的项目，须先完成签署再提交评审；签署后可办结。"""
    dossier_svc = _service("evidence_dossier")
    dossier = _assembled_dossier()

    audit_svc = _service("audit")
    audit, _ = audit_svc.create_entry({
        "评审项目": "古籍善本", "评审专家": "王专家", "评审结论": "同意维持濒危等级",
    })
    entry, message = audit_svc.run_action(audit["id"], "提交评审")
    assert entry is None
    assert "需先完成证据册签署" in message

    dossier_svc.run_action(dossier["id"], "开始签署")
    dossier_svc.run_action(dossier["id"], "完成签署")
    entry, message = audit_svc.run_action(audit["id"], "提交评审")
    assert entry is not None
    assert entry["status"] == "已确认"
    assert "已核对备审证据册" in entry["备注说明"]


def test_audit_without_dossier_keeps_legacy_flow():
    """没有证据册的项目维持原有评审流程。"""
    audit_svc = _service("audit")
    audit, _ = audit_svc.create_entry({
        "评审项目": "非遗项目样例3", "评审专家": "李专家", "评审结论": "同意",
    })
    entry, message = audit_svc.run_action(audit["id"], "提交评审")
    assert entry is not None
    assert entry["status"] == "已确认"


# ---- 接口层 ----

@pytest.fixture
def client():
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


def test_dossier_view_api_expands_evidence(client):
    """备审视图展开证据来源：当前评估、调查发现、待核材料、出勤单与回执。"""
    dossier = _assembled_dossier()

    response = client.get(f"/api/business/dossier-view/{dossier['id']}")
    assert response.status_code == 200
    view = response.json()
    assert view["证据册"]["登记编号"] == dossier["登记编号"]
    assert view["当前评估"]["登记编号"] == "ENDA-0004"
    locations = {item["调查地点"] for item in view["调查发现"]}
    assert locations == {"东库", "西库"}
    assert all(item["已入册"] for item in view["调查发现"])
    assert [item["调查编号"] for item in view["待核材料"]] == ["SURV-0006"]
    assert view["复评申请"]["登记编号"] == "REVQ-0001"

    response = client.get("/api/business/dossier-view/9999")
    assert response.status_code == 404


def test_dispatch_and_receipt_reject_manual_create(client):
    response = client.post("/api/dispatch", json={"values": {
        "复评申请编号": "REVQ-0001", "目的库房": "东库", "取样用途": "核验",
    }})
    assert response.json()["ok"] is False
    assert "生成今日派单" in response.json()["message"]

    response = client.post("/api/sign_receipt", json={"values": {"证据册编号": "DOSS-0001"}})
    assert response.json()["ok"] is False
    assert "开始签署" in response.json()["message"]


def test_action_api_carries_remark(client):
    """动作接口可携带备注参数：填报证据凭调查登记编号核对。"""
    dispatch = _dispatched_dispatch()
    client.post(f"/api/dispatch/{dispatch['id']}/actions", json={"action": "执行出勤"})
    response = client.post(
        f"/api/dispatch/{dispatch['id']}/actions",
        json={"action": "填报证据", "remark": "SURV-0004"},
    )
    assert response.json()["ok"] is True
    assert "已核对真实库房东库" in response.json()["message"]


def test_interrupted_receipt_queryable_via_api(client):
    """签署中断后，原回执仍可通过接口查询。"""
    svc = _service("evidence_dossier")
    dossier = _assembled_dossier()
    svc.run_action(dossier["id"], "开始签署")
    svc.run_action(dossier["id"], "中断签署")

    response = client.get("/api/sign_receipt/1")
    assert response.status_code == 200
    receipt = response.json()
    assert receipt["登记编号"] == "RCPT-0001"
    assert receipt["status"] == "已中断"
