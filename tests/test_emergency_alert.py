"""After "call 15": the human alert required by rule R2 (ch. 11)."""
import pytest

from medical_concierge.llm.client import simulated_agent
from test_scenarios import NOW, build_app

CHEST_PAIN = "Mon mari a une douleur dans la poitrine."


def _app(pathway="specialist_search"):
    return build_app(simulated_agent(pathway=pathway, request_id=42, specialty="cardiology", city="Paris"))


def test_red_flag_opens_a_human_alert():
    app = _app()
    app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert [(a.command_id, a.request_id) for a in app.emergency_desk.pending()] == [("D1", 42)]


def test_emergency_response_offers_a_direct_call_link():
    res = _app().handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert res["call_link"] == "tel:15"


def test_callback_is_promised_only_when_the_desk_is_staffed():
    app = _app()
    app.emergency_desk.staffed = True
    res = app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert "infirmière" in res["guidance"]


def test_unstaffed_desk_says_nobody_is_watching():
    res = _app().handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert "15" in res["guidance"]
    assert "Personne chez CareFlow ne suit ce message" in res["guidance"]


def test_emergency_spotted_by_the_agent_also_gives_guidance_and_alert():
    app = _app(pathway="emergency_15")
    res = app.handle_request("D1", "clemence", "clemence", 42, "J'ai comme un étau qui me serre.", NOW)
    assert res["verdict"] == "emergency_15_immediate"
    assert "15" in res["guidance"]
    assert len(app.emergency_desk.pending()) == 1
    assert all(e["stage"] != "eligibility_checked" for e in app.audit_log.get_case_record("D1"))


def test_replayed_emergency_repeats_guidance_without_second_alert():
    app = _app()
    first = app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    replay = app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert replay == first
    assert len(app.emergency_desk.pending()) == 1


def test_acknowledged_alert_leaves_the_queue_and_is_traced():
    app = _app()
    app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert app.acknowledge_alert("D1", "Chloé", "care_coordinator") == "acknowledged"
    assert app.emergency_desk.pending() == []
    stages = [e["stage"] for e in app.audit_log.get_case_record("D1")]
    assert stages.index("human_alert_opened") < stages.index("human_alert_acknowledged")


@pytest.mark.parametrize("command_id, role, reason", [
    ("D1", "it_admin", "rejected: care team role required"),
    ("D2", "care_coordinator", "rejected: no pending alert"),
])
def test_invalid_acknowledgement_keeps_the_alert_open(command_id, role, reason):
    app = _app()
    app.handle_request("D1", "clemence", "clemence", 42, CHEST_PAIN, NOW)
    assert app.acknowledge_alert(command_id, "Chloé", role) == reason
    assert len(app.emergency_desk.pending()) == 1
