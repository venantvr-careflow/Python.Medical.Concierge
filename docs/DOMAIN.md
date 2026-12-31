# `DOMAIN.md` — Glossaire vivant par *Bounded Context* (vocabulaire fermé)

> **Rôle :** soutenir le pattern DDD **`Ubiquitous Language`** (Eric Evans, 2003) et servir d’ancrage (*LLM grounding*) aux assistants de code.
> **Règle :** n’introduire aucun concept métier, parcours, spécialité ni synonyme absent de ce fichier sans validation du responsable de contexte.
> **Convention :** prose métier en français, identifiants de code en anglais précis. Les sigles réglementaires français (`HDS`, `RPPS`, `EMERGENCY_15`) sont conservés tels quels.

---

## 1. Contexte `eligibility` (`NON_HDS`) — Resp. : Zoé & Mathis

| Terme métier (FR) | Identifiant code (EN) | Définition & rôle DDD | Synonymes interdits |
| --- | --- | --- | --- |
| Client (mutuelle) | `payer_client` | Mutuelle (client B2B) qui finance le contrat ; aucun accès médical. | `Customer`, `User`, `Client` |
| Bénéficiaire | `Beneficiary` | Personne couverte par une mutuelle, adhérent ou ayant droit. L’objet `Beneficiary` porte le contrat de l’adhérent titulaire, ses droits et ses ayants droit. | `User`, `Subscriber`, `Patient` |
| Ayant droit | `dependents` | Personne rattachée au contrat d’un adhérent (ex. Mila). | `Relative`, `FamilyMember` |
| Mineur rattaché | `minors` | Ayant droit mineur imposant `coordinator_review_required`. | `ChildFlag`, `Kid` |
| Garantie couverte | `benefits` | Service ouvert au contrat (`specialist_search`, `teleconsultation`, `nurse_coordination`). | `Plan`, `Option`, `Right` |
| Service d’éligibilité | `EligibilityService` | Service de domaine vérifiant les droits contractuels (R1), zéro donnée de santé. | `ContractChecker` |

## 2. Contexte `routing` (`HDS`, *Golden Path*) — Resp. : Gabrielle (`care_coordinator`) & Dr Louis (`physician`)

| Terme métier (FR) | Identifiant code (EN) | Définition & rôle DDD | Synonymes interdits |
| --- | --- | --- | --- |
| Demandeur | `requester` | Personne connectée qui soumet la demande (peut différer du patient). | `Caller`, `User`, `Client` |
| Patient | `patient` | Personne concernée par la demande de soin (secret médical). | `Client`, `User`, `Beneficiary` |
| Demande de prise en charge | `CareRequest` | **Aggregate Root** appliquant les invariants R2, R4 et R6. | `Order`, `Ticket`, `Case`, `Request` |
| Parcours | `CARE_PATHWAYS` | Taxonomie fermée des suites possibles : `logistics_info`, `specialist_search`, `teleconsultation`, `nurse_coordination`, `emergency_15`. | `Flow`, `Route`, `Workflow`, `Action` |
| Proposition d’orientation | `RoutingProposal` | *Value Object* produit par la traduction de la sortie LLM. | `AiDecision`, `AgentAction` |
| Drapeau rouge vital | `RED_FLAGS`, `detect_red_flag()` | Expressions françaises signalant une urgence vitale potentielle (R2). | `UrgencyKeyword`, `EmergencyFlag` |
| Verdict d’orientation | `decisions` | Résultat déterministe : `emergency_15_immediate`, `auto_logistics`, `supervised_search`, `coordinator_review_required`, `physician_review_required`, `rejected_ineligible`, `rejected_by_human`, `approved`. | `Status`, `ResultCode` |
| Traducteur protecteur | `pseudonymize_for_llm()`, `translate_proposal()`, `UntranslatableError` | **Anti-Corruption Layer** bidirectionnelle autour du LLM. | `Parser`, `Sanitizer` |
| Mémoire logistique | `LogisticsMemoryRepository`, `MemoryEntry` | **Repository** gouverné (liste blanche, expiration, `forget()`). | `AgentMemory`, `Scratchpad` |
| Saga d’effacement & anti-résurrection | `ErasureSaga`, `ExclusionList`, `ErasureReport`, `SummaryStore`, `SearchIndexStore`, `scan_bytes_for_tokens()` | Coordination de l’effacement RGPD sur les stockages secondaires, blocage des résurrections sur restauration de sauvegarde et contrôle octet par octet. | `DeleteJob`, `HardDelete` |
| Alerte humaine | `HumanAlert`, `EmergencyDesk.acknowledge()`, `MedicalConciergeApp.acknowledge_alert()` | Demande de rappel par une infirmière après `emergency_15_immediate` (R2). Ne porte que des identifiants, jamais de symptôme ; un rappel n’est promis que si la permanence est assurée (`staffed`). | `Ticket`, `Notification` |
| Effacement avec revue | `ErasureWorkflow`, `ErasureImpact`, `RESPONSE_DEADLINE_DAYS` | Demande d’effacement examinée puis approuvée (`approve()`) ou refusée avec motif (`reject()`) par l’équipe de soin (`CARE_TEAM_ROLES`), délai de réponse de 30 jours (`overdue_requests()`), terminée quand chaque abonné a répondu `erased` ou `retained` (R9). | `DeleteUser`, `AutoErase` |
| Données patient effacées | `PatientDataErased` | *Domain Event* envoyé aux abonnés qui détiennent une copie. | `UserDeleted` |
| Journal de décision | `DecisionAuditLog`, `MASKED_RED_FLAG` | Journal *append-only* chaîné SHA-256 écrit sur le moment ; masque les expressions sensibles de `RED_FLAGS`. | `AppLog`, `DebugLog`, `ChatHistory` |

## 3. Contexte `directory` (`PUBLIC_RPPS`) — Resp. : Manon

| Terme métier (FR) | Identifiant code (EN) | Définition & rôle DDD | Synonymes interdits |
| --- | --- | --- | --- |
| Praticien | `Practitioner` | Médecin référencé dans l’annuaire officiel RPPS. | `Doctor`, `Provider`, `Medic` |
| Numéro RPPS | `rpps_number` | Identifiant national du professionnel de santé. | `LicenseId`, `DoctorCode` |
| Spécialité médicale | `MEDICAL_SPECIALTIES` | Taxonomie fermée : `dermatology`, `cardiology`, `ophthalmology`, `pediatrics`, `general_practice`, `ent`, `gynecology`. | `Category`, `Tag`, `Department` |
| Secteur tarifaire | `fee_sector` / `max_sector` | Conventionnement secteur `1` ou `2`. | `PriceTier`, `Level` |
| Annuaire RPPS | `RppsDirectory` | Service de recherche sans identité patient ni symptôme (R5). | `DoctorDatabase` |

## 4. Contextes transverses `security` & `llm` — Resp. : Mathis & DPO santé

| Terme métier (FR) | Identifiant code (EN) | Définition & rôle DDD | Synonymes interdits |
| --- | --- | --- | --- |
| Registre des agents | `AgentRegistry`, `AgentRegistryEntry` | Déclaration officielle (propriétaire, suppléant, zone, date de revue, destinations approuvées). | `BotList`, `ConfigTable` |
| Mandat signé | `SignedMandate`, `MandateService` | Capacité courte durée signée HMAC-SHA256 liant `agent`, `requester`, `patient`, `request_id`, `actions`. | `UserToken`, `ApiKey`, `Session` |
| Gardien d’accès | `AccessGuardian` | *Policy Enforcement Point* vérifiant registre, revue, destination HDS, signature, révocation et portée. | `Middleware`, `Guardrail` |
| Moteur ABAC (PEP/PDP/PIP/PAP) | `AbacPolicyEngine`, `AccessPolicy`, `AccessDecision`, `Subject`, `Resource`, `Environment`, `SubjectStore` | Décision d’accès déclarative `deny-overrides` / `deny-by-default` avec rechargement sujet à chaque requête et séparation des tâches `it_admin`. | `RoleCheck`, `AdminFlag` |
| Registre TMaC / AI Act | `docs/ai-systems.json` | Déclaration structurée du système d’IA (rôle déployeur, risque limité, hôtes HDS, outils autorisés, capacités interdites, rétention journaux ≥ 180 j). | `ModelCard`, `PromptList` |
| Client LLM HDS | `OpenAICompatibleHdsClient`, `NonHdsDestinationError` | Adaptateur HTTP refusant toute destination hors `approved_hds_hosts`. | `ChatGptClient`, `OpenAiService` |
| Schéma d’outil | `PROPOSE_ROUTING_TOOL_SCHEMA` | Contrat JSON *tool calling* (`propose_routing`), garanti sans terme diagnostic/prescription (ADR-012). | `PromptSchema`, `FunctionDef` |
