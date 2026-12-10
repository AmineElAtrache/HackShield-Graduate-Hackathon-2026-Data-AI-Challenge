# VeriClaim · dossier de livraison

Le prototype évalue un sinistre automobile à partir d'une déclaration, d'un devis et d'une photo. Il conserve les preuves, les clauses, le montant proposé et le résultat de la vérification. La branche d'intégration est `BRANCH_Innovators`. La remise officielle reste à effectuer.

## Démonstration sur un autre ordinateur

1. **Sans installation**, ouvrir la courte vidéo sous-titrée, puis comparer le montant affiché à la page 1 du devis et aux citations de la décision. La vidéo illustre deux exécutions enregistrées à partir de pièces synthétiques. [Vidéo hors ligne](demo/synthetic-replay.webm) · [Devis original](demo/estimate-semantic.pdf) · [Décision enregistrée](demo/accepted-case.json)
2. **Pour utiliser l'application**, lancer l'API et l'interface, choisir `CLM-SYN-001`, puis charger la photo claire, le devis natif et le JSON de vision indiqués dans le guide. Le résultat attendu est un paiement de **1 550 €** et deux régions consultables. [Installation et fichiers à charger](SETUP.md#replay-photo-and-pdf-together-on-a-cpu)
3. **Pour examiner un échec**, reprendre le même devis avec la photo floue et le JSON correspondant. La décision passe en revue humaine, sans montant à payer. Le dossier enregistré conserve également le motif de rejet de la proposition du modèle. [Dossier en revue](demo/review-case.json)
4. **Pour la soutenance**, suivre le parcours de cinq minutes. Il couvre la décision vérifiée, une suspicion de fraude, la correction d'une pièce et les limites observées. [Parcours chronométré](results/DEMO.md)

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

Les deux profils ont retrouvé les décisions attendues pour **4/4 dossiers publics** et **40/40 scénarios synthétiques**. Sur les 40 scénarios, 12 décisions étaient automatiques, aucune en désaccord avec les résultats attendus. Le vérificateur a accepté **6/40** propositions du modèle. Un seul auteur a préparé ces dix familles de quatre variantes. La résolution d'une référence prouve que la source existe. Un lecteur doit encore vérifier que son contenu justifie la conclusion. [Protocole, dénominateurs et résultats](results/REPORT.md)

## Étapes restant à valider

| Priorité | Responsable | Critère de clôture |
| --- | --- | --- |
| 1 · Validation indépendante | Un second lecteur, avec Mounim | Revoir en aveugle les décisions, montants et citations sur des dossiers indépendants du développement. Consigner les désaccords. Relire ensemble les annotations protégées de vision. |
| 2 · Portabilité et soutenance | Amine ou un deuxième opérateur | Sur un autre poste, reprendre les deux chargements ci-dessus, vérifier le refus d'une photo associée au mauvais JSON et signer les conventions d'export. Répéter la présentation de cinq minutes. [Protocole des deux postes](eval/vision/B4_B5.md) |
| 3 · Remise officielle | Représentant de l'équipe | Confirmer dans l'espace participant le dépôt, la branche, le canal, l'échéance et les consignes relatives à l'IA. Faire approuver la révision, intégrer selon les consignes et conserver le reçu. [Consignes Git du dépôt de départ](COLLABORATION.md) |

**Périmètre du paquet.** La démonstration portable utilise les pièces synthétiques incluses. Les résultats chiffrés sur VehiDE sont disponibles dans le rapport. Une redistribution des photos d'évaluation ou du checkpoint ML2 exige une autorisation adaptée. Les médias privés de répétition et les poids restent sur le poste de test. [État des droits et vérifications](eval/vision/MVP_HANDOFF.md)

