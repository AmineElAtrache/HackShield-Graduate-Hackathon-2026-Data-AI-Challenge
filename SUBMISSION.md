# VeriClaim · dossier de livraison

Le prototype évalue un sinistre automobile à partir d'une déclaration, d'un devis et d'une photo. Il conserve les preuves, les clauses, le montant proposé et le résultat de la vérification. La branche de remise est `BRANCH_Innovators`. La remise officielle reste à effectuer.

Le rapport public, les deux vidéos et les sous-titres sont regroupés dans le [dossier de soumission](submission/).

## Démonstration sur un autre ordinateur

1. **Sans installation**, ouvrir la démonstration de 7 min 21 s, avec narration française et sous-titres anglais. Elle montre la décision, les conflits de preuves, la revue humaine et les résultats mesurés. [Démonstration complète (7:21)](https://drive.google.com/file/d/1N3b-sCKGd4-rlHshwCEZaZ6KnWQW_Djh/view?usp=sharing) · [Démonstration courte (2:50)](https://drive.google.com/file/d/13zaKuEY7FafDQQxwgusQGmK4yFWWWY-Y/view?usp=sharing) · [Devis original](demo/estimate-semantic.pdf) · [Décision enregistrée](demo/accepted-case.json)
2. **Pour utiliser l'application**, lancer l'API et l'interface, choisir `CLM-SYN-001`, puis charger la photo claire, le devis natif et le JSON de vision indiqués dans le guide. Le résultat attendu est un paiement de **1 550 €** et deux régions consultables. [Installation et fichiers à charger](SETUP.md#replay-photo-and-pdf-together-on-a-cpu)
3. **Pour examiner un échec**, reprendre le même devis avec la photo floue et le JSON correspondant. La décision passe en revue humaine, sans montant à payer. Le dossier enregistré conserve également le motif de rejet de la proposition du modèle. [Dossier en revue](demo/review-case.json)
4. **Pour la soutenance**, suivre le parcours de cinq minutes à deux. Amine présente le devis, la vérification et le contrôle de fraude. Mounim présente les régions photo et le conflit de date de la note vocale française. [Parcours chronométré](results/DEMO.md)

Les boîtes et les observations des photos de démonstration sont annotées à la main. Le devis aux libellés alternatifs a été traité par Qwen sur le poste de Mounim. Les sorties de ce traitement et celles du vérificateur Docker se trouvent dans le dossier accepté. Les essais distincts du détecteur sur la RTX 4060 sont documentés dans le rapport vision. [Résultats vision](eval/vision/results/STATUS.md)

## Pièces à examiner

| Élément demandé | Où le vérifier |
| --- | --- |
| Prototype exécutable et installation | [Guide CPU, OCR, GPU et Docker](SETUP.md) |
| Schéma et traçabilité des preuves | [Contrat EvidenceStore](contracts/evidence-store.schema.json) · [Preuves et citations d'une décision](demo/accepted-case.json) |
| Décision, score et raisons de la revue fraude | [Quatre cas organisateur et trois cas dégradés](results/common.json), notamment `CLM-SYN-003`, indice 0,60 et clause C-04 |
| Cas de revue, correction et historique | [Dossier dégradé](demo/review-case.json) · [Identifiants des versions et contrôles de l'interface](results/release-smoke.json) |
| Évaluation, coût, latence, erreurs et limites | [Rapport sinistres](results/REPORT.md) · [Rapport vision](eval/vision/results/STATUS.md) |
| Jeux de données, provenance et poids | [Manifeste des ressources](eval/vision/manifest.json) · [Guide des données](DATASETS.md) |

## Résultats du profil hybride

- Les profils déterministe, Qwen local et hybride ont chacun retrouvé la décision, la route et le montant attendus sur **4/4 dossiers publics** et **40/40 scénarios synthétiques**. Sur la matrice, le vérificateur a accepté **5/40** propositions Qwen locales et **28/40** propositions du profil hybride. Le p95 hybride sur les 40 scénarios était de **32,073 s**. Les frais Meta n'étaient pas renseignés dans la trace. Lors du premier essai local, **6/40** propositions Qwen avaient été acceptées. [Appels, vérification, latences et coûts](results/REPORT.md#hybrid-workstation-rerun)
- Lors de la première répétition hybride, les **6/6 notes vocales** ont suivi la route attendue, les codes de conflit étaient corrects pour **5/6**, et les **9/9 segments** ont été lus dans l'interface. Sur l'une des deux notes en darija, la transcription a perdu le 9 novembre et donné 50 € au lieu de 1 850 €. Le dossier est passé en revue humaine, paiement suspendu, avec un conflit de montant et une date à réécouter. Les essais utilisaient des voix synthétiques. [Résultats de la première répétition hybride](results/hybrid-voice-notes-retry.json)
- La recherche hybride a reproduit un **Recall@5 de 0,7083 sur 42 requêtes** et **50 clauses**. Une exclusion attendue manquait dans les cinq premiers résultats sur **2/14** requêtes qui en exigeaient une. Le profil de raisonnement est revenu aux clauses de base pour **3/4 dossiers publics** et **32/40 scénarios**. [Vérification de la recherche](results/hybrid-retrieval-check.json)

Muse Wonder 1.0 et Muse Voice Transcribe sont des services hébergés. Les tests leur ont transmis exclusivement des éléments de dossiers synthétiques et des enregistrements synthétiques. Les 40 scénarios et les 42 requêtes attendent une relecture en aveugle. L'existence d'une citation est vérifiée par le système. Un lecteur doit encore confirmer que son contenu justifie la conclusion. [Protocole et limites](results/REPORT.md)

Le champ `confidence` du [JSON de décision](results/example-decision.json) reste à `null`. VeriClaim vérifie la décision à partir des règles du contrat et des preuves citées sans estimer la probabilité qu’elle soit correcte. L’indice de risque de fraude est une mesure distincte.

## Étapes restant à valider

| Priorité | Responsable | Critère de clôture |
| --- | --- | --- |
| 1 · Validation indépendante | Un second lecteur, avec Mounim | Revoir en aveugle les scénarios, les citations, les clauses attendues des requêtes et les annotations protégées de vision. Consigner les désaccords. |
| 2 · Portabilité et soutenance | Amine et Mounim | Sur le poste d'Amine, reprendre les deux chargements ci-dessus, vérifier le refus d'une photo associée au mauvais JSON et valider les conventions d'export. Répéter ensemble la présentation de cinq minutes et relever le temps réel. [Protocole des deux postes](eval/vision/B4_B5.md) |
| 3 · Remise officielle | Représentant de l'équipe | Confirmer dans l'espace participant le dépôt, la branche, le canal, l'échéance et les consignes relatives à l'IA. Faire approuver la révision, intégrer selon les consignes et conserver le reçu. [Consignes Git du dépôt de départ](COLLABORATION.md) |

**Périmètre du paquet.** La démonstration portable utilise les pièces synthétiques incluses. Les résultats chiffrés sur VehiDE sont disponibles dans le rapport. Une redistribution des photos d'évaluation ou du checkpoint ML2 exige une autorisation adaptée. Les médias privés de répétition et les poids restent sur le poste de test. [État des droits et vérifications](eval/vision/MVP_HANDOFF.md)

La validation indépendante et la participation personnelle de chaque équipier sont à consigner séparément avant la remise.

Le parcours technique effectué en solo a validé **8/8 contrôles** dans Edge. La répétition à deux reste à consigner. Sur la page de benchmark, les 50 clauses constituent la référence exhaustive. En cas d'échec de la recherche sur un dossier, le profil hybride lit les cinq clauses de base. [Résultats de la répétition technique](results/hybrid-demo-check.json)

L'audit sur un export propre a reproduit les **4/4 dossiers organisateur**, les **3/3 cas dégradés** et les **45/45 références résolues**. Il détaille les preuves disponibles pour chaque critère public et les contrôles encore ouverts avant la remise. [Audit de livraison](results/RELEASE_AUDIT.md)

La nouvelle validation a retrouvé les routes et conflits attendus sur **6/6 enregistrements originaux** et a lu les **10/10 segments affichés**. Les lectures concordantes de la note en darija ont retrouvé le 9 novembre 2026. Le dossier a été orienté en revue humaine sous C-03 avec paiement suspendu. Le montant transcrit de 50 € est resté signalé comme non confirmé. La page de benchmark distingue désormais la référence de 50 clauses et le repli sur cinq clauses. [Nouvelle validation](results/darija-release-check.json)

Le dossier de passation décrit la vérification CPU sur un autre ordinateur, la décision attendue sur l'export vision et la remise des réponses à la revue en aveugle. [Passation à Amine](results/AMINE_HANDOFF.md)

## Rapport public et démonstrations

Le [rapport PDF sur GitHub](submission/VeriClaim-Innovators-Report.pdf) est la version publique. Il indique les noms des membres de l’équipe et ne contient pas les coordonnées d’inscription. Si les organisateurs les demandent, une copie contenant ces coordonnées leur est remise via le canal officiel. Les captures et fichiers de montage se conservent en local sous `demo/video/`. Les deux démonstrations sont disponibles sur Google Drive. Les fichiers de sous-titres anglais se trouvent dans le dossier de soumission. [Version complète](https://drive.google.com/file/d/1N3b-sCKGd4-rlHshwCEZaZ6KnWQW_Djh/view?usp=sharing) · [Version courte](https://drive.google.com/file/d/13zaKuEY7FafDQQxwgusQGmK4yFWWWY-Y/view?usp=sharing) · [Sous-titres de la version complète](submission/VeriClaim-Demo.en.srt) · [Sous-titres de la version courte](submission/VeriClaim-Demo-Short.en.srt)
