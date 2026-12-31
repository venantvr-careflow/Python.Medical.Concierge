# Orientation & Coordination — Spécification

- **Périmètre :** `routing` (Zone HDS)
- **Responsable métier :** Gabrielle (`care_coordinator`)
- **Validation clinique :** Dr Louis (`physician`)
- **Responsable technique :** Mathis
- **Glossaire de référence :** [`docs/DOMAIN.md`](DOMAIN.md)
- **Version des règles :** `v3`

## Règles

- **R1.** Un demandeur (`requester`) ne peut ouvrir un dossier (`CareRequest`) que pour lui-même ou pour un ayant droit (`dependents`) rattaché à son contrat.
- **R2.** Tout drapeau rouge vital détecté (`detect_red_flag`) déclenche immédiatement `emergency_15_immediate` et une alerte humaine, quelles que soient la proposition de l’IA et l’éligibilité du contrat. Le patient reçoit la consigne d’appeler le 15 et un lien d’appel direct. Un rappel n’est promis que si une infirmière est de permanence ; sinon, le message dit que personne ne suit la demande.
- **R3.** L’agent IA ne pose jamais de diagnostic et ne prescrit jamais ; il propose uniquement un parcours issu de `CARE_PATHWAYS`.
- **R4.** Autonomie graduée par type de demande :
  - `logistics_info` : **niveau 4** (`auto_logistics`) ;
  - `specialist_search` non urgente : **niveau 3** (`supervised_search`, relue par échantillon) ;
  - `teleconsultation` ou `nurse_coordination` : **niveau 2** (`coordinator_review_required`, approuvée par un `care_coordinator`) ;
  - dossier de mineur ou cas clinique complexe : **validation humaine obligatoire** (`coordinator_review_required` ou `physician_review_required`).
- **R5.** `eligibility` ne reçoit jamais de donnée de santé ; `directory` ne reçoit jamais l’identité ni les symptômes du patient.
- **R6.** Une même commande (`command_id`) n’ouvre qu’une seule décision (idempotence).
- **R7.** Tout parcours ou spécialité hors taxonomie fermée est refusé par `translate_proposal` (`UntranslatableError`) et confié à un `care_coordinator`.
- **R8.** Seules les préférences logistiques autorisées (`language`, `preferred_city`, `accessibility`) peuvent être mémorisées dans `LogisticsMemoryRepository`, avec une source, une date d’expiration et un effacement complet (`forget()`).
- **R9.** Demander l’effacement d’un patient n’efface rien : un membre de l’équipe de soin en voit d’abord l’impact, puis l’approuve (`approve()`) ou la refuse avec un motif (`reject()`), dans un délai de réponse de 30 jours (`RESPONSE_DEADLINE_DAYS`, suivi par `overdue_requests()`). Après approbation, chaque abonné qui détient une copie est prévenu et répond `erased`, ou `retained` avec un motif légal. L’effacement n’est terminé que lorsque tous ont répondu ; les silencieux sont relancés.

## Hors sujet

Diagnostic, ordonnance, facturation aux mutuelles, remboursement de soins.

## Questions ouvertes

- Délai maximal de conservation de la réponse brute du LLM dans `DecisionAuditLog` avant purge automatique (à trancher avec la DPO santé).
- Faut-il exiger `physician_review_required` pour tout patient de plus de 75 ans demandant `teleconsultation` ?
- La procédure de rappel après la consigne « Appelez le 15 » reste à valider par un médecin et un juriste.
