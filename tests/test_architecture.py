"""Architectural Fitness Functions, glossary sync, and non-MDR checks (ch. 6, 7, 23).

Inspects both `import ...` (ast.Import) and `from ... import ...` (ast.ImportFrom).
"""
import ast
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_ROOT = PROJECT_ROOT / "medical_concierge"

PLANNED_DEPS = {
    ("application", "directory"),
    ("application", "eligibility"),
    ("application", "routing"),
    ("application", "security"),
    ("routing", "routing"),
}

FORBIDDEN_CLINICAL_TERMS = {"diagnostic", "diagnosis", "prescribe", "prescription", "dosage", "clinical_triage"}


def _package_of(file_path: Path) -> str:
    rel = file_path.relative_to(PACKAGE_ROOT)
    return rel.parts[0] if len(rel.parts) > 1 else rel.stem


def _internal_import_targets(file_path: Path) -> set[str]:
    targets: set[str] = set()
    tree = ast.parse(file_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "medical_concierge" and len(parts) > 1:
                    targets.add(parts[1])
        elif isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "medical_concierge":
                if len(parts) > 1:
                    targets.add(parts[1])
                else:
                    targets |= {a.name for a in node.names}
    return targets


def actual_dependencies() -> set[tuple[str, str]]:
    deps: set[tuple[str, str]] = set()
    for file_path in PACKAGE_ROOT.rglob("*.py"):
        if file_path.name == "__init__.py":
            continue
        source = _package_of(file_path)
        for target in _internal_import_targets(file_path):
            deps.add((source, target))
    return deps


def test_planned_context_map_matches_actual_imports():
    assert actual_dependencies() == PLANNED_DEPS


def test_eligibility_non_hds_isolation():
    deps = {target for src, target in actual_dependencies() if src == "eligibility"}
    assert deps.isdisjoint({"routing", "llm", "directory"}), f"Forbidden dependency in eligibility: {deps}"


def test_directory_rpps_isolation():
    deps = {target for src, target in actual_dependencies() if src == "directory"}
    assert deps.isdisjoint({"routing", "eligibility", "llm"}), f"Forbidden dependency in directory: {deps}"


def test_llm_adapter_isolation():
    deps = {target for src, target in actual_dependencies() if src == "llm"}
    assert deps.isdisjoint({"eligibility", "directory", "routing"}), f"Forbidden LLM coupling: {deps}"


def test_security_isolation():
    deps = {target for src, target in actual_dependencies() if src == "security"}
    assert deps.isdisjoint({"routing", "eligibility", "directory", "llm"}), f"Forbidden security coupling: {deps}"


def test_domain_glossary_matches_closed_taxonomies():
    from medical_concierge.routing.rules import CARE_PATHWAYS, MEDICAL_SPECIALTIES

    glossary_text = (PROJECT_ROOT / "docs" / "DOMAIN.md").read_text(encoding="utf-8")
    missing = [term for term in sorted(CARE_PATHWAYS | MEDICAL_SPECIALTIES) if term not in glossary_text]
    assert not missing, f"Terms missing from docs/DOMAIN.md: {missing}"


def test_adr_012_tool_schema_stays_non_mdr():
    from medical_concierge.llm.client import PROPOSE_ROUTING_TOOL_SCHEMA

    params = PROPOSE_ROUTING_TOOL_SCHEMA["function"]["parameters"]
    props = set(params["properties"].keys())
    pathways = set(params["properties"]["pathway"]["enum"])
    assert props.isdisjoint(FORBIDDEN_CLINICAL_TERMS), f"Forbidden MDR fields: {props & FORBIDDEN_CLINICAL_TERMS}"
    assert pathways.isdisjoint(FORBIDDEN_CLINICAL_TERMS), f"Forbidden MDR pathways: {pathways & FORBIDDEN_CLINICAL_TERMS}"


def test_ai_systems_registry_matches_runtime_constants():
    from medical_concierge.application import HDS_LLM_HOST, ROUTING_AGENT_NAME
    from medical_concierge.llm.client import PROPOSE_ROUTING_TOOL_SCHEMA

    manifest = json.loads((PROJECT_ROOT / "docs" / "ai-systems.json").read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in manifest["systems"]}
    assert ROUTING_AGENT_NAME in by_id
    routing = by_id[ROUTING_AGENT_NAME]
    assert HDS_LLM_HOST in routing["approved_hds_hosts"]
    assert PROPOSE_ROUTING_TOOL_SCHEMA["function"]["name"] in routing["allowed_tools"]
    assert routing["risk_level"] == "limited"
    assert routing["logs_retention_days"] >= 180
    required_forbidden = {"diagnosis", "prescription", "dosage", "clinical_triage"}
    assert required_forbidden.issubset(set(routing["forbidden_capabilities"]))
    assert set(routing["forbidden_capabilities"]).issubset(FORBIDDEN_CLINICAL_TERMS)


def test_all_adrs_have_consequences_and_controls():
    adr_dir = PROJECT_ROOT / "docs" / "adr"
    expected_adrs = ("ADR-012", "ADR-015", "ADR-019", "ADR-021", "ADR-022", "ADR-023", "ADR-024")
    required_headings = (
        "## Problème",
        "## Décision",
        "## Options écartées",
        "## Conséquences",
        "## Contrôle",
        "## À revoir si",
    )
    for adr_id in expected_adrs:
        adr_file = adr_dir / f"{adr_id}.md"
        assert adr_file.is_file(), f"Missing ADR file: {adr_file}"
        text = adr_file.read_text(encoding="utf-8")
        assert "**Chapitres liés :**" in text, f"{adr_id} missing Chapitres liés"
        for heading in required_headings:
            assert heading in text, f"{adr_id} missing heading '{heading}'"
