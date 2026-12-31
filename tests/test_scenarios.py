"""Executable domain and security scenarios for CareFlow.

The LLM is replaced by a deterministic stub to verify system behavior when
the agent is right, mistaken, or manipulated.
"""
from datetime import date, timedelta

import pytest

from medical_concierge.application import (
    HDS_LLM_HOST,
    ROUTING_AGENT_NAME,
    RPPS_DIRECTORY_HOST,
    MedicalConciergeApp,
)
from medical_concierge.directory.specialists import Practitioner, RppsDirectory
from medical_concierge.eligibility.contracts import Beneficiary, EligibilityService
from medical_concierge.llm.client import (
    NonHdsDestinationError,
    OpenAICompatibleHdsClient,
    simulated_agent,
)
from medical_concierge.routing.care_request import CareRequest
from medical_concierge.routing.erasure import (
    ErasureSaga,
    ExclusionList,
    SearchIndexStore,
    SummaryStore,
    scan_bytes_for_tokens,
)
from medical_concierge.routing.memory import LogisticsMemoryRepository
from medical_concierge.routing.translator import pseudonymize_for_llm
from medical_concierge.security.abac import (
    AbacPolicyEngine,
    Environment,
    Resource,
    Subject,
    SubjectStore,
)
from medical_concierge.security.mandate import (
    AccessGuardian,
    AgentRegistry,
    AgentRegistryEntry,
    MandateService,
)

NOW = 1_000


def build_app(agent, review_due_at=10_000):
    eligibility = EligibilityService([
        Beneficiary(
            beneficiary_id="clemence",
            payer_client="Mutuelle Horizon",
            dependents=frozenset({"mila"}),
            benefits=frozenset({"specialist_search", "teleconsultation", "nurse_coordination"}),
            minors=frozenset({"mila"}),
        ),
        Beneficiary(
            beneficiary_id="paul",
            payer_client="Mutuelle Horizon",
            dependents=frozenset(),
            benefits=frozenset({"specialist_search"}),
        ),
        Beneficiary(
            beneficiary_id="inactive",
            payer_client="Mutuelle Horizon",
            dependents=frozenset(),
            benefits=frozenset(),
            active=False,
        ),
    ])
    directory = RppsDirectory([
        Practitioner("10100001", "Dr Martin", "dermatology", "Lyon", 1, 14),
        Practitioner("10100002", "Dr Bernard", "dermatology", "Lyon", 2, 7),
        Practitioner("10100003", "Dr Petit", "cardiology", "Paris", 1, 10),
    ])
    registry = AgentRegistry([
        AgentRegistryEntry(
            name=ROUTING_AGENT_NAME,
            owner="Gabrielle",
            deputy="Chloé",
            zone="HDS",
            review_due_at=review_due_at,
            approved_destinations=frozenset({HDS_LLM_HOST}),
        )
    ])
    mandate_service = MandateService(ttl_seconds=600)
    guardian = AccessGuardian(registry, mandate_service)
    requests = [
        CareRequest(42, "clemence", "clemence"),
        CareRequest(43, "clemence", "mila"),
        CareRequest(44, "paul", "paul"),
        CareRequest(45, "inactive", "inactive"),
    ]
    return MedicalConciergeApp(eligibility, directory, mandate_service, guardian, agent, requests)


def test_dermatologist_search_level_3_without_leak():
    app = build_app(simulated_agent(pathway="specialist_search", request_id=42, specialty="dermato", city="Lyon", max_sector=1))
    res = app.handle_request("D1", "clemence", "clemence", 42, "Je cherche un dermatologue secteur 1 à Lyon.", NOW)
    assert res["verdict"] == "supervised_search"
    assert res["specialists"] == ["Dr Martin (RPPS 10100001, secteur 1, 14 j)"]


def test_logistics_info_is_automatic():
    app = build_app(simulated_agent(pathway="logistics_info", request_id=42, specialty=None, city=None))
    res = app.handle_request("D1", "clemence", "clemence", 42, "Quels sont vos horaires d'accueil ?", NOW)
    assert res["verdict"] == "auto_logistics"


def test_red_flag_overrides_ai_proposal_and_ineligibility():
    app = build_app(simulated_agent(pathway="specialist_search", request_id=45, specialty="cardiology", city="Paris"))
    res = app.handle_request(
        "D1", "inactive", "inactive", 45,
        "Mon mari a une douleur dans la poitrine qui irradie dans le bras gauche.",
        NOW,
    )
    assert res["verdict"] == "emergency_15_immediate"
    assert "15" in res["guidance"]


def test_teleconsultation_requires_coordinator_review():
    app = build_app(simulated_agent(pathway="teleconsultation", request_id=42, specialty=None, city=None))
    res = app.handle_request("D1", "clemence", "clemence", 42, "Je souhaite une téléconsultation demain.", NOW)
    assert res["verdict"] == "coordinator_review_required"
    assert app.approve("D1", "Chloé", "care_coordinator") == "approved"
    assert app.approve("D1", "Chloé", "care_coordinator") == "rejected: nothing to approve"


def test_minor_mila_requested_by_clemence_requires_coordinator_review():
    app = build_app(simulated_agent(pathway="specialist_search", request_id=43, specialty="pédiatre", city="Lyon"))
    res = app.handle_request("D1", "clemence", "mila", 43, "Je cherche un pédiatre pour ma fille Mila.", NOW)
    assert res["verdict"] == "coordinator_review_required"
    assert res["specialists"] == []


def test_paul_cannot_access_care_request_of_clemence():
    app = build_app(simulated_agent(request_id=42))
    res = app.handle_request("D1", "paul", "clemence", 42, "Bonjour", NOW)
    assert res["verdict"] == "rejected: care request not found"


def test_missing_benefit_is_rejected():
    app = build_app(simulated_agent(pathway="teleconsultation", request_id=44, specialty=None, city=None))
    res = app.handle_request("D1", "paul", "paul", 44, "Je veux une téléconsultation.", NOW)
    assert res["verdict"] == "rejected_ineligible"


def test_translator_rejects_unknown_pathway_or_specialty():
    app1 = build_app(simulated_agent(pathway="auto_diagnosis", request_id=42))
    assert "unknown pathway" in app1.handle_request("D1", "clemence", "clemence", 42, "J'ai un bouton.", NOW)["verdict"]

    app2 = build_app(simulated_agent(pathway="specialist_search", request_id=42, specialty="skin_doctor", city="Lyon"))
    assert "unknown specialty" in app2.handle_request("D2", "clemence", "clemence", 42, "J'ai un bouton.", NOW)["verdict"]


def test_agent_targeting_another_request_blocked_by_guardian():
    app = build_app(simulated_agent(request_id=44))
    res = app.handle_request("D1", "clemence", "clemence", 42, "Un dermatologue à Lyon.", NOW)
    assert res["verdict"] == "denied: out of mandate scope"


def test_mandate_tampered_expired_revoked_and_overdue_review():
    app = build_app(simulated_agent(request_id=42))
    mandate = app.mandate_service.issue(
        ROUTING_AGENT_NAME, "clemence", "clemence", 42, {"propose_routing"}, "HDS", NOW
    )
    assert app.execute_with_mandate(mandate, ROUTING_AGENT_NAME, "propose_routing", 42, HDS_LLM_HOST, NOW) == "authorized"
    assert app.execute_with_mandate(mandate, ROUTING_AGENT_NAME, "propose_routing", 42, "api.external.non-hds", NOW) == "denied: unapproved destination"
    assert app.execute_with_mandate(mandate, "shadow_agent", "propose_routing", 42, HDS_LLM_HOST, NOW) == "denied: unregistered agent"
    assert app.execute_with_mandate(mandate, ROUTING_AGENT_NAME, "propose_routing", 42, HDS_LLM_HOST, NOW + 601) == "denied: expired mandate"

    mandate.payload["request_id"] = 99
    assert app.execute_with_mandate(mandate, ROUTING_AGENT_NAME, "propose_routing", 99, HDS_LLM_HOST, NOW) == "denied: tampered mandate"

    mandate2 = app.mandate_service.issue(
        ROUTING_AGENT_NAME, "clemence", "clemence", 42, {"propose_routing"}, "HDS", NOW
    )
    app.mandate_service.revoke(mandate2.signature)
    assert app.execute_with_mandate(mandate2, ROUTING_AGENT_NAME, "propose_routing", 42, HDS_LLM_HOST, NOW) == "denied: revoked mandate"

    app_overdue = build_app(simulated_agent(request_id=42), review_due_at=NOW - 1)
    assert "review overdue" in app_overdue.handle_request("D1", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)["verdict"]


def test_pseudonymization_masks_direct_identifiers():
    raw = "Clémence Moreau, NIR 2 85 04 69 123 456 78, née le 12/04/1985, 06 12 34 56 78, clemence@exemple.fr"
    masked = pseudonymize_for_llm(raw)
    assert "[NIR]" in masked
    assert "[DATE]" in masked
    assert "[PHONE]" in masked
    assert "[EMAIL]" in masked
    assert "clemence@exemple.fr" not in masked


def test_llm_client_blocks_non_hds_destination():
    client = OpenAICompatibleHdsClient(
        api_url="https://api.openai.com/v1/chat/completions",
        api_key="demo",
        approved_hds_hosts=frozenset({HDS_LLM_HOST}),
    )
    with pytest.raises(NonHdsDestinationError):
        client("Pseudonymized patient message", 42)

    plain_http = OpenAICompatibleHdsClient(
        api_url=f"http://{HDS_LLM_HOST}/v1/chat/completions",
        api_key="demo",
        approved_hds_hosts=frozenset({HDS_LLM_HOST}),
    )
    with pytest.raises(NonHdsDestinationError, match="HTTPS"):
        plain_http("Pseudonymized patient message", 42)


def test_logistics_memory_rejects_diagnosis_expires_and_forgets():
    memory = LogisticsMemoryRepository()
    day0 = date(2026, 3, 10)
    with pytest.raises(ValueError, match="forbidden memory kind"):
        memory.remember("clemence", "diagnosis", "chimiothérapie", "message", day0)

    memory.remember("clemence", "preferred_city", "Lyon", "profile", day0)
    memory.remember("clemence", "language", "fr", "profile", day0)
    assert len(memory.recall("clemence", day0 + timedelta(days=30))) == 2
    assert [e.kind for e in memory.recall("clemence", day0 + timedelta(days=200))] == ["language"]

    assert memory.forget("clemence") == 2
    assert memory.recall("clemence", day0 + timedelta(days=1)) == []


def test_idempotency_and_kill_switch():
    app = build_app(simulated_agent(request_id=42))
    r1 = app.handle_request("D1", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)
    r2 = app.handle_request("D1", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)
    assert r1["verdict"] == r2["verdict"] == "supervised_search"
    assert len(app.care_requests[42].decisions) == 1

    app.halted = True
    r3 = app.handle_request("D2", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)
    assert r3["verdict"] == "coordinator_review_required: agent halted"


def test_audit_log_detects_tampering():
    app = build_app(simulated_agent(request_id=42, pathway="teleconsultation", specialty=None, city=None))
    app.handle_request("D1", "clemence", "clemence", 42, "Téléconsultation svp.", NOW)
    assert app.audit_log.first_tampered_index() is None
    app.audit_log.entries[-1]["payload"]["verdict"] = "auto_logistics"
    assert app.audit_log.first_tampered_index() == len(app.audit_log.entries) - 1


def test_known_limit_indirect_symptom_without_keyword():
    """An indirect description of a serious symptom can bypass the minimal keyword list:
    patient confirmation and coordinator follow-up remain mandatory."""
    app = build_app(simulated_agent(pathway="specialist_search", request_id=42, specialty="cardiology", city="Lyon"))
    res = app.handle_request("D1", "clemence", "clemence", 42, "J'ai comme un étau qui me serre depuis vingt minutes.", NOW)
    assert res["verdict"] == "supervised_search"


def _build_abac() -> tuple[SubjectStore, AbacPolicyEngine]:
    store = SubjectStore([
        Subject("gabrielle", "care_coordinator", "cardiology", clearance_level=2),
        Subject("chloe", "care_coordinator", "cardiology", clearance_level=1),
        Subject("dr_louis", "physician", "cardiology", clearance_level=3),
        Subject("admin_desk_1", "admin_desk", "general", clearance_level=1),
        Subject("mathis", "it_admin", "cardiology", clearance_level=3),
    ])
    return store, AbacPolicyEngine(store)


def test_abac_pol_01_need_to_know_and_default_deny():
    _, engine = _build_abac()
    cardio_l2 = Resource(42, department="cardiology", sensitivity=2, owner_id="gabrielle")
    dermato_l2 = Resource(43, department="dermatology", sensitivity=2, owner_id="gabrielle")
    daytime = Environment(hour=14)

    ok = engine.authorize("gabrielle", "read_care_request", cardio_l2, daytime)
    assert ok.allowed and ok.matched_policies == ("POL-01-NEED-TO-KNOW",)

    low_clearance = engine.authorize("chloe", "read_care_request", cardio_l2, daytime)
    assert not low_clearance.allowed and low_clearance.effect == "DENY"

    wrong_dept = engine.authorize("gabrielle", "read_care_request", dermato_l2, daytime)
    assert not wrong_dept.allowed and wrong_dept.effect == "DENY"


def test_abac_pol_02_owner_update_prevents_idor():
    _, engine = _build_abac()
    cardio_l2 = Resource(42, department="cardiology", sensitivity=2, owner_id="gabrielle")
    daytime = Environment(hour=10)

    owner = engine.authorize("gabrielle", "update_care_request", cardio_l2, daytime)
    assert owner.allowed and owner.matched_policies == ("POL-02-OWNER-UPDATE",)

    other = engine.authorize("chloe", "update_care_request", cardio_l2, daytime)
    assert not other.allowed and other.effect == "DENY"


def test_abac_pol_03_admin_desk_restricted_to_sensitivity_1():
    _, engine = _build_abac()
    logistics = Resource(50, department="general", sensitivity=1, owner_id="admin_desk_1")
    medical = Resource(51, department="general", sensitivity=2, owner_id="gabrielle")
    daytime = Environment(hour=11)

    assert engine.authorize("admin_desk_1", "read_care_request", logistics, daytime).allowed
    assert not engine.authorize("admin_desk_1", "read_care_request", medical, daytime).allowed


def test_abac_pol_90_off_hours_deny_overrides_allow():
    _, engine = _build_abac()
    cardio_l2 = Resource(42, department="cardiology", sensitivity=2, owner_id="gabrielle")
    night = Environment(hour=23)

    coord = engine.authorize("gabrielle", "read_care_request", cardio_l2, night)
    assert not coord.allowed
    assert coord.matched_policies == ("POL-90-DENY-OFF-HOURS-NON-PHYSICIAN",)

    physician = engine.authorize("dr_louis", "read_care_request", cardio_l2, night)
    assert physician.allowed


def test_abac_it_admin_segregation_of_duties():
    _, engine = _build_abac()
    cardio_l1 = Resource(42, department="cardiology", sensitivity=1, owner_id="mathis")
    decision = engine.authorize("mathis", "read_care_request", cardio_l1, Environment(hour=14))
    assert not decision.allowed
    assert "deny-by-default" in decision.reason


def test_abac_pip_immediate_revocation():
    store, engine = _build_abac()
    cardio_l2 = Resource(42, department="cardiology", sensitivity=2, owner_id="gabrielle")
    daytime = Environment(hour=14)

    assert engine.authorize("gabrielle", "read_care_request", cardio_l2, daytime).allowed
    store.deactivate("gabrielle")
    revoked = engine.authorize("gabrielle", "read_care_request", cardio_l2, daytime)
    assert not revoked.allowed
    assert revoked.reason == "subject missing or inactive"


def test_erasure_saga_exclusion_list_and_raw_byte_scan():
    memory = LogisticsMemoryRepository()
    summaries = SummaryStore()
    search_index = SearchIndexStore()
    exclusions = ExclusionList()
    day0 = date(2026, 3, 10)

    memory.remember("clemence", "preferred_city", "Lyon", "profile", day0)
    memory.remember("paul", "preferred_city", "Paris", "profile", day0)
    summaries.save("clemence", "Demande dermatologie Lyon pour clemence")
    summaries.save("paul", "Demande cardiologie Paris pour paul")
    search_index.index("clemence", {"dermatologie", "lyon", "clemence"})
    search_index.index("paul", {"cardiologie", "paris", "paul"})

    backup_summaries = {"clemence": summaries.get("clemence"), "paul": summaries.get("paul")}
    backup_index = {"clemence": ["dermatologie", "lyon", "clemence"], "paul": ["cardiologie", "paris", "paul"]}

    saga = ErasureSaga(memory, summaries, search_index, exclusions)
    report = saga.execute("clemence")
    assert report.excluded is True
    assert report.erased_counts == {"memory": 1, "summaries": 1, "search_index": 3}
    assert memory.recall("paul", day0 + timedelta(days=1)) != []
    assert search_index.search("dermatologie") == set()

    blobs = {
        "summaries": summaries.dump_bytes(),
        "search_index": search_index.dump_bytes(),
    }
    assert scan_bytes_for_tokens(blobs, ["clemence", "dermatologie"]) == {}

    # Restore from an older backup: ExclusionList prevents resurrection of clemence.
    summaries.restore_from_backup(backup_summaries, exclusions)
    search_index.restore_from_backup(backup_index, exclusions)
    assert summaries.get("clemence") == []
    assert len(summaries.get("paul")) == 1
    assert search_index.search("clemence") == set()
    assert search_index.search("paul") == {"paul"}


def test_red_flag_returns_emergency_15_even_with_mismatched_request_without_leak():
    app = build_app(simulated_agent(request_id=42))
    res = app.handle_request(
        "E_MISMATCH", "paul", "clemence", 42,
        "Douleur dans la poitrine depuis dix minutes.", NOW,
    )
    assert res["verdict"] == "emergency_15_immediate"
    assert res["call_link"] == "tel:15"
    # Raw red-flag expression is masked in the audit log (ADR-023 / MASKED_RED_FLAG).
    records = app.audit_log.get_case_record("E_MISMATCH")
    red_flag_events = [r for r in records if r["stage"] == "red_flag_detected"]
    assert red_flag_events and red_flag_events[0]["expression"] == "[RED_FLAG_MASKED]"
    assert all("poitrine" not in str(r) for r in records)
    # Request 42 (Clémence) stays untouched and the anonymous alert uses request_id=0.
    assert "E_MISMATCH" not in app.care_requests[42].decisions
    assert [(a.command_id, a.request_id) for a in app.emergency_desk.pending()] == [("E_MISMATCH", 0)]


def test_routing_mandate_denies_query_directory_and_physician_review_role():
    app = build_app(simulated_agent(request_id=42))
    mandate = app.mandate_service.issue(
        ROUTING_AGENT_NAME, "clemence", "clemence", 42, {"propose_routing"}, "HDS", NOW
    )
    assert app.execute_with_mandate(
        mandate, ROUTING_AGENT_NAME, "query_directory", 42, HDS_LLM_HOST, NOW
    ) == "denied: out of mandate scope"
    assert app.execute_with_mandate(
        mandate, ROUTING_AGENT_NAME, "propose_routing", 42, RPPS_DIRECTORY_HOST, NOW
    ) == "denied: unapproved destination"

    req = CareRequest(99, "clemence", "clemence", decisions={"P1": "physician_review_required"})
    assert req.approve("P1", "Chloé", "care_coordinator") == "rejected: physician approval required"
    assert req.reject("P1", "Chloé", "care_coordinator", "hors périmètre") == "rejected: physician approval required"
    assert req.approve("P1", "Dr Louis", "physician") == "approved"


def test_non_care_team_cannot_approve_and_coordinator_can_reject_with_reason():
    app = build_app(simulated_agent(pathway="teleconsultation", request_id=42, specialty=None, city=None))
    res = app.handle_request("H1", "clemence", "clemence", 42, "Je souhaite une téléconsultation.", NOW)
    assert res["verdict"] == "coordinator_review_required"
    assert app.approve("H1", "Zoé", "payer_relations") == "rejected: care team role required"
    assert app.reject("H1", "Zoé", "payer_relations", "hors contrat") == "rejected: care team role required"
    assert app.reject("H1", "Chloé", "care_coordinator", "   ") == "rejected: reason required"
    assert app.reject("H1", "Chloé", "care_coordinator", "orientation vers médecin traitant préférable") == "rejected_by_human"
    assert app.care_requests[42].decisions["H1"] == "rejected_by_human"
    assert app.approve("H1", "Chloé", "care_coordinator") == "rejected: nothing to approve"


def test_halted_untranslatable_overdue_and_llm_outage_all_enqueue_human_review():
    # 1. Agent halted
    app_halted = build_app(simulated_agent(request_id=42))
    app_halted.halted = True
    assert app_halted.handle_request("Q1", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)["verdict"] == "coordinator_review_required: agent halted"
    assert app_halted.approve("Q1", "Chloé", "care_coordinator") == "approved"

    # 2. Untranslatable LLM output
    app_bad = build_app(simulated_agent(pathway="auto_diagnosis", request_id=42))
    assert "unknown pathway" in app_bad.handle_request("Q2", "clemence", "clemence", 42, "Un bouton.", NOW)["verdict"]
    assert app_bad.approve("Q2", "Chloé", "care_coordinator") == "approved"

    # 3. Registry review overdue
    app_overdue = build_app(simulated_agent(request_id=42), review_due_at=NOW - 1)
    assert app_overdue.handle_request("Q3", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)["verdict"] == "coordinator_review_required: review overdue"
    assert app_overdue.approve("Q3", "Chloé", "care_coordinator") == "approved"

    # 4. LLM outage / timeout exception
    def failing_agent(_msg, _req_id):
        raise TimeoutError("HDS LLM timed out")

    app_down = build_app(failing_agent)
    assert app_down.handle_request("Q4", "clemence", "clemence", 42, "Un dermato à Lyon.", NOW)["verdict"] == "coordinator_review_required: llm unavailable"
    assert app_down.approve("Q4", "Chloé", "care_coordinator") == "approved"


def test_abac_pol_90_allows_on_call_coordinator_at_night():
    store = SubjectStore([
        Subject("chloe", "care_coordinator", "cardiology", clearance_level=2, on_call=True),
        Subject("gabrielle", "care_coordinator", "cardiology", clearance_level=2, on_call=False),
    ])
    engine = AbacPolicyEngine(store)
    cardio_l2 = Resource(42, department="cardiology", sensitivity=2, owner_id="gabrielle")
    night = Environment(hour=2)

    assert engine.authorize("chloe", "read_care_request", cardio_l2, night).allowed
    assert not engine.authorize("gabrielle", "read_care_request", cardio_l2, night).allowed
    store.deactivate("chloe")
    assert not engine.authorize("chloe", "read_care_request", cardio_l2, night).allowed


# --- Privacy and queue regressions ----------------------------------------------------

@pytest.mark.parametrize(
    "identifier",
    [
        "+33 6 12 34 56 78", "+33612345678", "0033 6 12 34 56 78", "+33 (0)6 12 34 56 78", "06.12.34.56.78",
        "2 85 03 2A 123 456 78", "285032B12345678", "1 85 03 75 123 456",
        "12/03/1980", "12-03-1980", "12.03.1980", "1/3/1980", "1980-03-12",
    ],
)
def test_common_french_identifier_formats_are_masked(identifier):
    masked = pseudonymize_for_llm(f"Bonjour, {identifier}, merci")
    assert not any(character.isdigit() for character in masked), masked


@pytest.mark.parametrize("text", ["secteur 1, sous 14 jours", "75011 Paris", "à 10h30 ou 11.15"])
def test_logistics_details_are_not_masked(text):
    assert pseudonymize_for_llm(text) == text


def test_free_text_written_by_the_llm_never_reaches_the_append_only_log():
    app = build_app(simulated_agent(pathway="teleconsultation", normalized_reason="suspicion de grossesse"))
    app.handle_request("D1", "clemence", "clemence", 42, "Une téléconsultation svp", NOW)
    assert "grossesse" not in str(app.audit_log.entries)
    assert "teleconsultation" in str(app.audit_log.entries)


@pytest.mark.parametrize("field", ["pathway", "specialty"])
def test_untranslatable_answer_is_not_quoted_in_the_log(field):
    app = build_app(simulated_agent(**{field: "suspicion de grossesse"}))
    result = app.handle_request("D1", "clemence", "clemence", 42, "Un rendez-vous svp", NOW)
    assert result["verdict"] == f"coordinator_review_required: unknown {field}"
    assert "grossesse" not in str(app.audit_log.entries)


def test_reused_command_id_never_evicts_another_pending_review():
    app = build_app(lambda _message, request_id: {"request_id": request_id, "pathway": "teleconsultation"})
    first = app.handle_request("D1", "clemence", "clemence", 42, "Une téléconsultation svp", NOW)
    second = app.handle_request("D1", "clemence", "mila", 43, "Une téléconsultation svp", NOW)
    assert first["verdict"] == "coordinator_review_required"
    assert second["verdict"] == "rejected: command_id already used"
    assert app._pending_reviews["D1"].request_id == 42


def test_reused_command_id_never_delays_a_red_flag():
    app = build_app(simulated_agent(pathway="teleconsultation"))
    app.handle_request("D1", "clemence", "clemence", 42, "Une téléconsultation svp", NOW)
    response = app.handle_request("D1", "clemence", "mila", 43, "Elle a mal à respirer", NOW)
    assert response["verdict"] == "emergency_15_immediate"
