"""Erasure with human review and subscriber acknowledgements (ch. 15)."""
from datetime import date, timedelta

import pytest

from medical_concierge.routing.audit_log import DecisionAuditLog
from medical_concierge.routing.erasure import (
    ErasureSaga,
    ExclusionList,
    SearchIndexStore,
    SummaryStore,
)
from medical_concierge.routing.erasure_workflow import ErasureWorkflow
from medical_concierge.routing.memory import LogisticsMemoryRepository


class Setup:
    def __init__(self):
        self.memory = LogisticsMemoryRepository()
        self.memory.remember("clemence", "preferred_city", "Lyon", "profile", date(2026, 12, 28))
        self.summaries = SummaryStore()
        self.summaries.save("clemence", "Recherche spécialiste à Lyon")
        self.summaries.save("paul", "Horaires")
        self.index = SearchIndexStore()
        self.index.index("clemence", {"Lyon", "secteur 1"})
        self.exclusions = ExclusionList()
        self.log = DecisionAuditLog()
        saga = ErasureSaga(self.memory, self.summaries, self.index, self.exclusions)
        self.workflow = ErasureWorkflow(saga, self.log)
        self.received = []

    def subscribe(self, name):
        self.workflow.subscribe(name, lambda event: self.received.append((name, event.patient)))

    def approved(self, *names):
        for name in names:
            self.subscribe(name)
        self.workflow.request("E1", "clemence")
        assert self.workflow.approve("E1", "Gabrielle", "care_coordinator") == "approved"
        return self.workflow


@pytest.fixture
def s():
    return Setup()


def test_request_shows_the_impact_and_erases_nothing(s):
    s.subscribe("teleconsultation")
    impact = s.workflow.request("E1", "clemence")
    assert impact.local_counts == {"memory": 1, "summaries": 1, "search_index": 2}
    assert impact.subscribers == ("teleconsultation",)
    assert s.workflow.status("E1") == "review_required"
    assert s.summaries.get("clemence") != []
    assert s.received == []


def test_only_the_care_team_can_approve(s):
    s.workflow.request("E1", "clemence")
    assert s.workflow.approve("E1", "Mathis", "it_admin") == "rejected: care team role required"
    assert s.summaries.get("clemence") != []


def test_approval_erases_local_data_of_that_patient_only(s):
    s.approved()
    assert s.summaries.get("clemence") == []
    assert s.summaries.get("paul") == ["Horaires"]
    assert s.workflow.status("E1") == "completed"


def test_approval_notifies_every_subscriber(s):
    s.approved("teleconsultation", "eligibility")
    assert s.received == [("teleconsultation", "clemence"), ("eligibility", "clemence")]


def test_erasure_is_complete_only_when_all_subscribers_answered(s):
    workflow = s.approved("teleconsultation", "eligibility")
    workflow.acknowledge("E1", "eligibility", "erased")
    assert workflow.status("E1") == "awaiting_subscribers"
    assert workflow.pending_subscribers("E1") == ["teleconsultation"]
    workflow.acknowledge("E1", "teleconsultation", "retained", reason="durée légale du dossier")
    assert workflow.status("E1") == "completed"


@pytest.mark.parametrize("subscriber, outcome, expected", [
    ("teleconsultation", "retained", "rejected: legal reason required"),
    ("teleconsultation", "maybe", "rejected: unknown outcome"),
    ("stranger", "erased", "rejected: no answer expected"),
])
def test_invalid_answer_does_not_complete_the_erasure(s, subscriber, outcome, expected):
    workflow = s.approved("teleconsultation")
    assert workflow.acknowledge("E1", subscriber, outcome) == expected
    assert workflow.status("E1") == "awaiting_subscribers"


def test_reminder_reaches_only_silent_subscribers(s):
    workflow = s.approved("teleconsultation", "eligibility")
    workflow.acknowledge("E1", "eligibility", "erased")
    s.received.clear()
    assert workflow.remind("E1") == ["teleconsultation"]
    assert s.received == [("teleconsultation", "clemence")]


def test_unreachable_subscriber_stays_pending_without_blocking_others(s):
    def unreachable(_event):
        raise ConnectionError("partner down")

    s.workflow.subscribe("teleconsultation", unreachable)
    workflow = s.approved("eligibility")
    assert s.received == [("eligibility", "clemence")]
    assert workflow.pending_subscribers("E1") == ["teleconsultation", "eligibility"]


def fail_once(store):
    """The store is down for the first erasure, then answers normally."""
    erase = store.erase

    def unavailable(_patient):
        store.erase = erase
        raise ConnectionError("store down")

    store.erase = unavailable


def test_backup_restored_after_a_partial_failure_does_not_resurrect_the_patient(s):
    backup = {"clemence": s.summaries.get("clemence")}
    fail_once(s.index)
    s.workflow.request("E1", "clemence")
    with pytest.raises(ConnectionError):
        s.workflow.approve("E1", "Gabrielle", "care_coordinator")
    s.summaries.restore_from_backup(backup, s.exclusions)
    assert s.summaries.get("clemence") == []


def test_partial_failure_is_visible_and_can_be_resumed(s):
    s.subscribe("teleconsultation")
    fail_once(s.index)
    s.workflow.request("E1", "clemence")
    with pytest.raises(ConnectionError):
        s.workflow.approve("E1", "Gabrielle", "care_coordinator")
    assert s.workflow.status("E1") == "awaiting_local_erasure"
    assert s.workflow.remind("E1") == ["teleconsultation"]
    assert s.index.count("clemence") == 0
    assert s.received == [("teleconsultation", "clemence")]
    assert s.workflow.status("E1") == "awaiting_subscribers"


def test_erasure_cannot_be_approved_twice(s):
    workflow = s.approved("teleconsultation")
    assert workflow.approve("E1", "Gabrielle", "care_coordinator") == "rejected: nothing to approve"
    assert len(s.received) == 1


def test_request_id_cannot_be_reused(s):
    s.workflow.request("E1", "clemence")
    with pytest.raises(ValueError):
        s.workflow.request("E1", "paul")


def test_trace_proves_the_review_without_naming_the_patient(s):
    s.approved("teleconsultation").acknowledge("E1", "teleconsultation", "erased")
    record = s.log.get_case_record("E1")
    assert [e["stage"] for e in record] == ["erasure_requested", "erasure_approved", "erasure_acknowledged"]
    assert record[1]["reviewer"] == "Gabrielle"
    assert "clemence" not in str(record)


def test_care_team_can_reject_with_reason_and_keeps_data(s):
    s.workflow.request("E1", "clemence")
    assert s.workflow.reject("E1", "Gabrielle", "care_coordinator", "obligation légale de conservation") == "rejected"
    assert s.workflow.status("E1") == "rejected"
    assert s.summaries.get("clemence") != []
    assert s.workflow.approve("E1", "Gabrielle", "care_coordinator") == "rejected: nothing to approve"
    record = s.log.get_case_record("E1")
    assert [e["stage"] for e in record] == ["erasure_requested", "erasure_rejected"]
    assert record[1]["reason"] == "obligation légale de conservation"
    assert "clemence" not in str(record)


@pytest.mark.parametrize("role, reason, approve_first, expected", [
    ("it_admin", "motif valide", False, "rejected: care team role required"),
    ("care_coordinator", "   ", False, "rejected: rejection reason required"),
    ("care_coordinator", "motif valide", True, "rejected: nothing to reject"),
])
def test_rejection_requires_care_team_role_and_reason(s, role, reason, approve_first, expected):
    s.workflow.request("E1", "clemence")
    if approve_first:
        s.workflow.approve("E1", "Gabrielle", "care_coordinator")
    assert s.workflow.reject("E1", "Gabrielle", role, reason) == expected


def test_overdue_requests_tracks_30_day_deadline(s):
    day0 = date(2026, 12, 28)
    s.workflow.request("E1", "clemence", requested_on=day0)
    s.workflow.request("E2", "paul", requested_on=day0)
    assert s.workflow.overdue_requests(day0 + timedelta(days=30)) == []
    assert s.workflow.overdue_requests(day0 + timedelta(days=31)) == ["E1", "E2"]
    s.workflow.approve("E1", "Gabrielle", "care_coordinator")
    s.workflow.reject("E2", "Gabrielle", "care_coordinator", "dossier médical actif")
    assert s.workflow.overdue_requests(day0 + timedelta(days=31)) == []
