# Parcours JPO (nouvelle logique) : note de passation

À lire avant de fusionner ou de reprendre ce travail, que vous soyez un collaborateur ou une IA.
Mis à jour le 17 décembre 2026 (branche `parcours-jpo-section-dediee`).

## 1. En une phrase

Le site a désormais **deux routes** pour analyser un client :

| Route | Où | Pour quoi |
|---|---|---|
| **Route standard** (existante) | `index.html` (dépôt au stand ou en ligne) puis `conseiller.html`, onglets **Diagnostics**, **Satisfaction**, **Chartes d'honoraires** | Check-up 360 : le client dépose ses documents, l'analyse et le rapport Word sont produits et suivis par le conseiller. Les courriers d'honoraires 2027 (PR #14, `chartes-honoraires`) en font partie. |
| **Parcours JPO** (nouvelle logique) | `portefeuille.html`, onglet **Parcours JPO (nouvelle logique)** de l'espace conseiller | Portefeuille des clients du cabinet : une page par client avec fiche honoraires, chiffres, **analyse préalable**, entretien, check-up d'une page, fiche de description, impressions. |

Les deux routes se rejoignent sur un seul point : le **barème de l'honoraire 2027** (`backend/app/honoraires_calcules.py`), commun aux courriers d'honoraires et à la fiche honoraires.
Rien de la route standard n'a été supprimé ni remplacé par le Parcours JPO.

## 2. Pourquoi « je ne vois pas les éléments » après une fusion

Presque tout le Parcours JPO est **déjà sur `main`** et déployé (voir l'historique au § 6). S'il n'apparaît pas :

1. **Les migrations Supabase ne sont pas appliquées.** Sans elles, `portefeuille.html` affiche « La base n'a pas encore les tables… » au lieu des clients. À coller dans *Supabase > SQL Editor*, **dans cet ordre** (chacune peut être rejouée sans risque) :
   1. `supabase/migrations/20261216120000_chartes_honoraires.sql` (route standard, PR #14 ; peut-être déjà appliquée par le collaborateur)
   2. `supabase/migrations/20261216180000_portefeuille_fiche_kpi.sql` (tables `portefeuille` et `offre_tarifs`)
   3. `supabase/migrations/20261217100000_portefeuille_honoraires.sql` (colonne `portefeuille.honoraires`)
   4. `supabase/migrations/20261217120000_analyses_prealables.sql` (table `analyses_prealables`)
2. **Le portefeuille n'est pas importé.** Dans `portefeuille.html`, bouton d'import, fichier `portefeuille_import.csv` (il est dans les fichiers du projet, **pas dans Git** : il contient des données clients et le dépôt est public).
3. On regarde l'onglet **Diagnostics** : c'est la route standard. Le Parcours JPO est sous l'onglet **Parcours JPO (nouvelle logique)**.

## 3. Ce que contient le Parcours JPO

### 3.1 Liste du portefeuille (`portefeuille.html`)
- Import du fichier de suivi (CSV), filtres (tous, pas encore venus, venus, aujourd'hui), collaborateur, recherche.
- Case **Venu** par client, export CSV.
- Impression de **toutes les fiches honoraires** (une page A4 par client) et de la **fiche vierge**.
- Clic sur le nom d'un client : sa page unique `portefeuille.html#client/<id>`.

### 3.2 Page d'un client (une seule page, on fait défiler)
Sections, dans l'ordre :
1. **Le client** : coordonnées, NCC, secteur, effectif, collaborateur, jour prévu, interlocuteur.
2. **Fiche honoraires** (remplie en ligne, enregistrée, imprimable à l'identique) :
   - 01 *Prestations actuelles* : missions à cocher seulement ; une case montant **facultative** (M ou A) par rubrique ; champ « honoraire actuel » (ce que le client paie aujourd'hui). À défaut : somme des rubriques, puis honoraire déjà connu du portefeuille.
   - 02 *Honoraire 2027* = **1 % du chiffre d'affaires de l'année** (minimum 60 000 F par an, sur devis au-delà de 200 millions F) **÷ 12 + le montant des applications Flow retenues**. Le CA se saisit sur la fiche ; sinon il est repris des chiffres du client. Écart avec aujourd'hui affiché.
   - 03 *Perspective 2027 : adhésion CGA* : lignes libellé + montant (8 au plus) et total. **Aucun montant en dur.**
   - En-tête : codes QR du portail du cabinet (https://portaildck.dc-knowing.com/) et du site JPO (https://jpo-checkup.vercel.app/).
3. **Les chiffres du dernier exercice** (pour le check-up).
4. **Analyse préalable** : rappel des deux routes, puis l'analyse : dépôt de balance, grand livre, états financiers PDF ou export FNE, et saisies de montants → CA, charges, impôts (estimé, comptabilisé, payé, reste dû), déclaré saisi à la main, FNE, risques, plan pas à pas, report des chiffres dans la fiche. Une analyse gardée **par exercice**. Les fichiers déposés ne sont pas conservés. Bouton **Fiche de description à imprimer**.
5. **L'entretien** : note, projets 2027, attentes, suite à donner, applications recommandées.
6. **Check-up du client** : page KPI imprimable (chiffres clés, où est parti l'argent, conseils, offre 2027).
Barre du bas : Enregistrer, Enregistrer et imprimer la fiche honoraires, Imprimer le check-up, Venu.

### 3.3 Fiche de description (`fiche-description.html?client=<id>`)
Page A4 imprimable à partir de l'analyse préalable du client, codes QR en en-tête.

### 3.4 Fiche d'invitation des prospects (pas encore sur `main`)
Branche `invitation-prospect` : `invitation.html`, `assets/js/invitation.js`, `assets/css/invitation.css`, note `docs/INVITATION_PROSPECT.md`. Rien d'autre n'est touché : fusion sans conflit attendue.

### 3.5 Fichiers PDF hors du dépôt
Dans les fichiers du projet (pas dans Git, données clients) : `jpo/fiches-honoraires/` (134 fiches + fiche vierge ; générateur `jpo/fiches-honoraires/.outil/fiches.py`, commande `python3 fiches.py portefeuille_import.csv sortie.pdf [--vierge]`), `jpo/portefeuille_import.csv`, `jpo/plan-portefeuille-2027.csv`, rapport et fiche de route.

## 4. Où se trouve chaque élément

### Front (`checkup360-front/checkup360-front/`)
| Fichier | Rôle |
|---|---|
| `portefeuille.html` | Page du Parcours JPO (charge `config.js`, `preact.min.js`, `api.js`, `analyse-prealable.js`, `app-portefeuille.js`) |
| `assets/js/app-portefeuille.js` | Liste, page client, fiche honoraires en ligne et A4, check-up, routage `#client/<id>` |
| `assets/js/analyse-prealable.js` | Section Analyse préalable ; se branche par `window.JPO_SECTIONS['analyse-balance']` (clé à ne pas renommer) |
| `assets/js/fiche-description.js`, `fiche-description.html` | Fiche de description |
| `assets/css/portefeuille.css`, `analyse-prealable.css`, `fiche-description.css` | Styles (charte JPO : noir, or #FFD700 / #F2C200, crème #FEF9E7, Sora, Plus Jakarta Sans, JetBrains Mono) |
| `assets/img/qr-portail-dck.svg`, `qr-jpo-checkup.svg` | Codes QR |
| `assets/js/api.js` | Appels `admin.portefeuille`, `admin.client`, `admin.majClient`, analyse, fiche de description |
| `assets/js/app-conseiller.js` | Route standard ; seul lien vers le Parcours JPO : l'onglet `portefeuille` |

### Back (`backend/app/`)
| Fichier | Rôle |
|---|---|
| `portefeuille.py` | Import CSV, validation de la fiche, fiche honoraires (`valider_honoraires`, `calcul_honoraires`), check-up KPI, offre 2027 |
| `honoraires_calcules.py` | Barème commun aux deux routes : 1 %, minimum 60 000 F/an, sur devis > 200 M F (PR #14) |
| `analyse_prealable.py` | Lecture balance, grand livre, états financiers, FNE ; calculs de l'analyse |
| `main.py` | Points d'entrée (ci-dessous) ; erreur 503 lisible si une migration manque |

### Points d'entrée API (tous réservés aux conseillers)
- `GET /api/admin/portefeuille` : liste, tarifs, applications, missions
- `GET /api/admin/portefeuille.csv` : export
- `POST /api/admin/portefeuille/import` : import du fichier de suivi
- `POST /api/admin/portefeuille` : ajout d'un client
- `GET` / `PATCH /api/admin/portefeuille/{id}` : fiche du client (avec `honoraires_calcul`)
- `POST /api/admin/portefeuille/{id}/venu`
- `POST /api/admin/analyse`, `POST /api/admin/analyse/vue` : analyse d'essai sans fiche (rien n'est gardé)
- `GET` / `POST` / `PATCH /api/admin/portefeuille/{id}/analyse` : analyse préalable du client (par exercice)
- `GET /api/admin/portefeuille/{id}/fiche-description`

### Tests
`backend/tests/test_portefeuille.py`, `backend/tests/test_analyse_prealable.py`, `supabase/tests/10_isolation_et_corrections.sql` (lancés par la CI : lint, tests, couverture, migrations et isolation).

## 5. Ce qui reste à faire
- **Liste des missions** de la fiche honoraires à caler sur le bilan et le portail du cabinet (le bilan est attendu).
- **Montants CGA** : répartition à confirmer (environ 86 000 F au total selon l'utilisateur, non confirmé) ; à saisir sur chaque fiche.
- **Prix 2027 des applications Flow** : non décidés (table `offre_tarifs`, à remplir).
- **Minimum de 60 000 F par an** : barème repris des courriers d'honoraires (PR #14) ; à confirmer pour la JPO.
- **IBIC et taux CNPS** non estimés dans l'analyse préalable (aucun taux validé).
- Fusion de la branche `invitation-prospect`.
- Côté Supabase : appliquer les migrations du § 2, puis importer le portefeuille.

## 6. Historique sur `main`
| Date | Commit | Contenu |
|---|---|---|
| 16/12 19:33 | 30d4b91 | Portefeuille JPO, case Venu, check-up d'une page, offre 2027 |
| 17/12 10:25 | 5e1bd67 | Fiches honoraires à imprimer |
| 17/12 10:45 | d10ba35 | Fiche honoraires en ligne, page unique par client |
| 17/12 10:54 | 91bd4a5 | Analyse préalable (balance, grand livre) |
| 17/12 12:05 | 95a1e56 | PR #14 `chartes-honoraires` (route standard : courriers d'honoraires, barème 1 % / 60 000 F) |
| 17/12 12:35 | b44d19d | Fiche de description |
| 17/12 12:42 | aa16c6e | Fiche honoraires : 1 % du CA + applications, CGA, codes QR |
| 17/12 12:41 | 9e00eb2 | Espace conseiller : date et heure de dépôt, filtre des dossiers de test, formulaire sans jours de passage (route standard ; origine à confirmer par l'équipe, rien n'y a été annulé) |

## 7. Ce que change cette branche (`parcours-jpo-section-dediee`)
Rien de fonctionnel n'est retiré. Seulement :
- onglet de l'espace conseiller renommé **Parcours JPO (nouvelle logique)** (`app-conseiller.js`, une chaîne) ;
- en-tête de `portefeuille.html` : « Parcours JPO · nouvelle logique » et « Route standard : Diagnostics » ;
- section **Analyse préalable** (ancien titre « Analyse de la balance ») avec le rappel des deux routes et les liens vers la route standard ;
- cette note.

## 8. Fusionner sans casser `main`
**Règle à partir du 17 décembre 2026 après-midi : on ne pousse plus sur `main`.** On pousse une branche nommée pour le travail ; un collaborateur la relit et la fusionne.

1. `git fetch origin && git checkout parcours-jpo-section-dediee && git merge origin/main` (doit passer sans conflit ; sinon garder les deux côtés, ne rien retirer de la route standard).
2. Ouvrir une PR vers `main` ; attendre les 4 contrôles verts (*API Python*, *Front, rendu Word et Edge Function*, *Migrations et isolation des données*, *Vercel*).
3. Fusionner, puis vérifier le déploiement Vercel.
4. Appliquer les migrations manquantes (§ 2) **après** le déploiement si ce n'est pas déjà fait. Aucune migration nouvelle dans cette branche.
5. Fusionner ensuite `invitation-prospect` de la même façon.

## 9. Règles à respecter (collaborateur ou IA)
- Une branche par groupe de travail, nommée pour ce travail ; pas de travail sans rapport sur une branche existante.
- **Aucune donnée client dans Git** (dépôt public). Les CSV et PDF clients restent dans les fichiers du projet.
- **Ne pas modifier le Google Sheet** du portefeuille (il est modifiable par lien).
- Les migrations sont appliquées par l'équipe dans le SQL Editor, jamais depuis le code.
- Front : Preact avec `h()`, sans gabarit ; la CSP interdit les scripts en ligne (styles en ligne autorisés).
- Textes de l'interface en français, charte JPO (jaune, or, blanc, un peu de noir).
- Ne pas renommer la clé `window.JPO_SECTIONS['analyse-balance']` ni l'identifiant `#analyse-balance` : l'analyse préalable s'y branche.
- Montants non validés (CGA, prix des applications, taux) : champs à saisir, jamais de chiffre en dur.
