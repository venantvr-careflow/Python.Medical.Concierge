# Consignes pour l’assistant de code — CareFlow (`medical-concierge`)

Responsable métier : Gabrielle (directrice de la coordination médicale, `care_coordinator`).
Validation clinique : Dr Louis (médecin référent, `physician`).
Responsable technique : Mathis.

## Avant de modifier le code
- Lis `docs/DOMAIN.md`, `docs/specification.md` et les ADR au statut « acceptée » dans `docs/adr/`.
- Prends `medical_concierge/routing/` comme **Golden Path (vertical slice de référence)** pour tout nouveau module.
- Respecte la frontière HDS : aucune donnée de santé dans `medical_concierge/eligibility/`, aucune identité ni symptôme dans `medical_concierge/directory/`.

## Langage ubiquitaire (vocabulaire fermé)
- Interdiction d’introduire un nouveau concept métier, un parcours, une spécialité ou un synonyme absent de `docs/DOMAIN.md` (ex. pas de `Order`, `Ticket`, `User` ou `Doctor`).
- Tous les artéfacts de code (modules, classes, méthodes, constantes, tests) s’écrivent en **anglais précis** selon `docs/DOMAIN.md`.

## Interdits
- Ne modifie ni les tests d’architecture, ni les ADR, ni `RED_FLAGS` sans accord humain explicite.
- Ne logue jamais un message patient brut, un NIR, un téléphone ou un symptôme.
- Ne branche jamais un client LLM sans vérification de la liste blanche `approved_hds_hosts`.

## Avant de proposer un changement
- Lance `python3 -m pytest -v`.
- En cas de contradiction entre une demande, `docs/DOMAIN.md`, `docs/specification.md` ou un ADR, arrête-toi et pose la question.
