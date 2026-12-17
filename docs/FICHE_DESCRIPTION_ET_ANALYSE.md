# Analyse préalable et fiche de description (branche `fiche-description-sources`)

Partie « nouvelle logique JPO ». La note de passation générale est `docs/NOUVELLE_LOGIQUE_JPO.md`
(branche `parcours-jpo-section-dediee`) ; cette note ne couvre que l'analyse et la fiche de description.

## Ce que fait la branche

L'analyse préalable d'un client ne dépend plus de la seule balance. Par exercice, elle part de :

| Source | Comment elle est reconnue | `niveau` |
|---|---|---|
| Balance générale | colonne de comptes + débit/crédit | `balance` |
| Grand livre | colonnes compte, date, débit/crédit | `grand_livre` |
| États financiers SYSCOHADA (PDF/Excel) | libellés des états | `etats` |
| Export FNE | colonnes de factures normalisées | (complète la FNE) |
| Fichiers de ventes, achats, charges/dépenses, salaires/paie | nom du fichier ou de la feuille, ou titres de colonnes, plus une colonne de montant, sans colonne « compte » ni débit/crédit | `pieces` |
| Montants saisis à la main par le conseiller | formulaire « Saisir les montants à la main » | `saisie` |

Les pièces et les montants saisis sont reportés sur des comptes SYSCOHADA de travail (701, 601, 605, 611,
622, 641, 658, 661, 664, 671, 681, 521, 411, 401, TVA 4431/4451/4441, ITS 4471, CNPS 4311, impôt sur le
résultat 4411/891), puis les mêmes calculs que pour la balance s'appliquent. Ce qui n'est pas connu reste
vide (`None`), jamais 0 : pas de « reste dû 0 F » ni de « aucun impôt ne restait dû » inventé.
Chaque montant garde son origine (« fichier des ventes », « saisi à la main »…), affichée dans la fiche.

Quand une balance et un fichier des ventes sont déposés ensemble, un point d'attention compare les deux CA.

## Points d'entrée

- `POST /api/admin/portefeuille/{id}/analyse` : dépôt de fichiers (inchangé, accepte les pièces).
- `POST /api/admin/portefeuille/{id}/analyse/montants` : montants saisis. Corps : `exercice` (20xx),
  `ca`, `achats`, `services`, `transports`, `autres_achats`, `impots_taxes`, `salaires`, `charges_sociales`,
  `financier`, `tresorerie` (peut être négative), `creances`, `dettes_fournisseurs`, et pour
  `tva`, `its`, `cnps`, `benefices` : `<code>_du`, `<code>_paye`, `<code>_reste`. Entiers en F CFA.
- `GET /api/admin/portefeuille/{id}/fiche-description` : la fiche du client (`ca_reference` = CA retenu
  pour l'honoraire 1 %).
- `GET /api/admin/fiche-description/vierge` : la fiche vierge à remplir au stylo.

Pages : `fiche-description.html?client=<id>` (remplie) et `fiche-description.html?vierge=1` (vierge).

## Base de données

Aucune nouvelle migration. Les analyses sont gardées dans `analyses_prealables`
(migration `20261217120000_analyses_prealables.sql`, à appliquer par l'équipe si ce n'est pas fait).

## Tests

`backend/tests/test_analyse_prealable.py` : pièces sans balance, TTC seul, paie sans CNPS, pièces + balance
comparées, fichier non reconnu, montants saisis, montants invalides, fiche vierge, points d'entrée.
Données synthétiques uniquement : le dépôt est public, aucune donnée client.

## Ce qui reste à décider

- Les tarifs 2027 des applications (la fiche les affiche en blanc s'ils ne sont pas saisis).
- Les taux IBIC et CNPS ne sont pas estimés (pas de taux validé) ; l'outil compare seulement ce qui est lu.

## Fusion

Branche partie de `main` (9e00eb2). Elle fusionne sans conflit dans `main`.
Avec `parcours-jpo-section-dediee`, un seul conflit, dans `assets/js/fiche-description.js`
(deux messages « Aucune analyse pour ce client… ») : garder la version de cette branche-ci,
qui dit déjà « section « Analyse préalable » ».
