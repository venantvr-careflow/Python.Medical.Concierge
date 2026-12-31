"""Domain rules maintained by Gabrielle (care_coordinator) and Dr Louis (physician). No AI here."""

RULES_VERSION = "v3"
MANDATE_TTL_SECONDS = 600               # 10 minutes
COORDINATOR_ESCALATION_SLA_HOURS = 4

# Roles allowed to answer an emergency alert or approve an erasure.
CARE_TEAM_ROLES = frozenset({"care_coordinator", "physician"})

# Closed taxonomy of allowed care pathways (R3, R7).
CARE_PATHWAYS = frozenset({
    "logistics_info",
    "specialist_search",
    "teleconsultation",
    "nurse_coordination",
    "emergency_15",
})

PATHWAY_ALIASES = {
    "logistics_info": "logistics_info",
    "logistics": "logistics_info",
    "specialist_search": "specialist_search",
    "specialist": "specialist_search",
    "teleconsultation": "teleconsultation",
    "téléconsultation": "teleconsultation",
    "teleconsult": "teleconsultation",
    "nurse_coordination": "nurse_coordination",
    "coordinator": "nurse_coordination",
    "emergency_15": "emergency_15",
}

# Closed taxonomy of supported medical specialties.
MEDICAL_SPECIALTIES = frozenset({
    "dermatology",
    "cardiology",
    "ophthalmology",
    "pediatrics",
    "general_practice",
    "ent",
    "gynecology",
})

SPECIALTY_ALIASES = {
    "dermatology": "dermatology",
    "dermatologist": "dermatology",
    "dermatologue": "dermatology",
    "dermato": "dermatology",
    "cardiology": "cardiology",
    "cardiologist": "cardiology",
    "cardiologue": "cardiology",
    "ophthalmology": "ophthalmology",
    "ophthalmologist": "ophthalmology",
    "ophtalmologue": "ophthalmology",
    "ophtalmo": "ophthalmology",
    "pediatrics": "pediatrics",
    "pediatrician": "pediatrics",
    "pédiatre": "pediatrics",
    "general_practice": "general_practice",
    "generalist": "general_practice",
    "généraliste": "general_practice",
    "ent": "ent",
    "orl": "ent",
    "gynecology": "gynecology",
    "gynecologist": "gynecology",
    "gynécologue": "gynecology",
}

# Minimal illustrative French red-flag expressions validated by Dr Louis (R2).
# Never replaces a full clinical emergency protocol.
RED_FLAGS = (
    "douleur thoracique",
    "douleur dans la poitrine",
    "douleur poitrine",
    "irradie dans le bras",
    "difficulte a respirer",
    "mal a respirer",
    "etouffe",
    "perte de connaissance",
    "paralysie",
    "bouche deformee",
    "visage paralyse",
    "trouble de la parole",
    "avc",
    "saignement abondant",
    "idees suicidaires",
    "me tuer",
)

# Allowed logistics preference kinds and retention durations in days (R8).
MEMORY_RETENTION_DAYS = {
    "language": 365,
    "preferred_city": 180,
    "accessibility": 365,
}
