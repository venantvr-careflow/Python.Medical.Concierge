# CareFlow — Medical Concierge HDS (`Python.Medical.Concierge`)

Code d’accompagnement du chapitre 23 de *« Concevoir par le métier à l’heure des modèles de langage »*. CareFlow, ses personnages et ses données sont fictifs.

Dans le manuscrit, ce projet se trouve dans le dossier `code/medical-concierge/` : c’est ce chemin que citent les ADR.

Les explications sont en français ; les artéfacts de code (dossiers, modules, classes, méthodes, constantes, tests) sont en **anglais précis**, alignés sur le glossaire vivant [`docs/DOMAIN.md`](docs/DOMAIN.md).

```bash
git clone https://github.com/venantvr-careflow/Python.Medical.Concierge.git
cd Python.Medical.Concierge
python3 -m pytest -v
```

Python 3.10 ou plus. **Aucune dépendance externe** hors `pytest` pour les tests (le client LLM utilise la bibliothèque standard `urllib.request`).

## Les trois périmètres DDD (et la frontière HDS)

| Dossier | Périmètre | Zone | Rôle |
| --- | --- | --- | --- |
| `medical_concierge/eligibility/` | Éligibilité & Contrats | **NON_HDS** | Vérifie qu’un demandeur agit pour lui-même ou un ayant droit rattaché à son contrat et possède la garantie demandée. Zéro donnée de santé. |
| `medical_concierge/directory/` | Annuaire & Spécialistes | **PUBLIC_RPPS** | Recherche des médecins spécialistes par spécialité, ville et secteur tarifaire. Zéro identité patient, zéro symptôme. |
| `medical_concierge/routing/` | Orientation & Coordination *(Golden Path / Vertical Slice)* | **HDS** | Règles métier, détection déterministe des drapeaux rouges, traducteur protecteur (ACL), agrégat `CareRequest`, mémoire logistique gouvernée, saga d’effacement distribuée (`erasure.py` avec `ExclusionList` et scan octet par octet, puis `erasure_workflow.py` pour la revue humaine et les abonnés), alerte humaine après un drapeau rouge (`emergency.py`), journal chaîné SHA-256. |
| `medical_concierge/security/` | Registre, Mandat, Gardien & ABAC | Transverse | Registre des agents, mandats signés HMAC-SHA256, révocation, vérification indépendante des droits et destinations HDS, moteur ABAC PEP/PDP/PIP/PAP (`abac.py`, `deny-overrides` / `deny-by-default`, séparation `it_admin`). |
| `docs/ai-systems.json` | Gouvernance TMaC / AI Act | Transverse | Déclaration du système d’IA (rôle `deployer`, risque limité, hôte HDS, outils autorisés, rétention des journaux), contrôlée automatiquement par `tests/test_architecture.py`. |
| `medical_concierge/llm/` | Adaptateur LLM | **HDS** | Schéma d’outil (*tool calling*) `propose_routing`, client compatible OpenAI / Mistral / vLLM / Ollama avec liste blanche de destinations HDS, et fabrique simulée pour les tests. |
| `medical_concierge/application.py` | Orchestration | Transverse | Assemble les périmètres sans court-circuiter `AccessGuardian`. |

## Le chemin d’une demande

```text
patient message
  → detect_red_flag (deterministic, overrides everything)
      ↳ red flag: call-15 guidance + HumanAlert to the nurse, stop here
  → pseudonymize_for_llm (NIR, phone, email, date of birth)
  → SignedMandate + AccessGuardian (registry, review due, HDS allowlist, before LLM call)
  → LLM agent (proposes JSON tool call propose_routing)
  → translate_proposal (Anti-Corruption Layer, closed dictionaries)
  → AccessGuardian (verifies mandate matches target request_id)
  → emergency_15 short-circuit (stops before NON_HDS eligibility)
  → EligibilityService.verify (NON_HDS zone, zero health data)
  → CareRequest.evaluate (invariants R2, R4, R6)
  → RppsDirectory.search (deterministic orchestrator, only specialty, city, max_sector)
  → DecisionAuditLog (SHA-256 hash-chained decision record)
```

## Brancher un vrai LLM hébergé en HDS (ou en local)

`OpenAICompatibleHdsClient` lit une API compatible OpenAI (par exemple un serveur **vLLM** ou **Ollama** hébergé en zone certifiée HDS, ou une API **Mistral** dans un périmètre contractuel HDS validé).

```bash
export LLM_API_URL="https://llm-hds.internal/v1/chat/completions"
export LLM_API_KEY="votre-cle-secours"
export LLM_MODEL="mistral-small-2503"
```

Le client refuse d’émettre la moindre requête si l’hôte de `LLM_API_URL` ne figure pas explicitement dans `approved_hds_hosts` (`NonHdsDestinationError`).

## Quelles sont les limites de ce code ?

Un exemple pédagogique, pas un dispositif médical ni un produit prêt pour la production :

- stockage en mémoire uniquement (pas de base de données chiffrée HDS ni de gestion de concurrence) ;
- pas d’authentification forte réelle (FranceConnect / Pro Santé Connect / OAuth2) ;
- secret HMAC généré au démarrage (en production : coffre-fort matériel / HSM / service d’identité éprouvé) ;
- la liste `RED_FLAGS` est une illustration minimale qui ne remplace jamais un protocole médical complet validé par un médecin.

## Licence

Copyright 2026 venantvr. Code sous licence [Apache 2.0](LICENSE).
