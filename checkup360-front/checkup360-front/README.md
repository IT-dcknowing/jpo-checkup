# Check-up 360 — front-end (Journées Portes Ouvertes DC-KNOWING)

Front statique, sans étape de build : HTML + CSS + JavaScript, avec Preact (11 Ko, inclus) pour le rendu.
Il fonctionne en **mode démo** (aucun appel réseau) ou **branché sur la backend FastAPI** décrite dans la spécification v2.0.

## Contenu

```
index.html                 Site visiteur : accueil, connexion par code e-mail, formulaire en 6 étapes,
                           suivi en direct (SSE), résultat, « Mes diagnostics » (rapports, invitation, programme, entretien)
conseiller.html            Espace conseillers (connexion JWT, liste du jour, détail, actions) — non indexé
rapport.html               Modèle visuel du rapport PDF de 3 pages A4 (imprimable)
config.js                  Réglages : mode démo ou adresse de l'API
assets/css/jpo.css         Charte JPO (noir, or, fond millimétré, Poppins, Sora, Plus Jakarta Sans, JetBrains Mono)
assets/css/conseiller.css  Styles de l'espace conseillers
assets/js/api.js           SEUL fichier qui parle à la backend (routes, formats, mode démo)
assets/js/formulaire-k.js  Définitions du formulaire (libellés, valeurs envoyées), partagées visiteur et conseillers
assets/js/app-visiteur.js  Logique du site visiteur
assets/js/app-conseiller.js Logique de l'espace conseillers
assets/js/dc-runtime.js    Petit moteur de gabarits (<sc-if>, <sc-for>, {{ trous }}) au-dessus de Preact
assets/js/vendor/          Preact 10 (licence MIT incluse)
assets/img/                Logo DC-KNOWING
references/emails.html     Maquettes des 3 e-mails (code de connexion, rapport envoyé, erreur de lecture)
```

Le balisage de chaque page est dans un `<script type="text/x-template">` en bas du fichier HTML :
on y modifie les textes et la mise en page ; la logique est dans `assets/js/app-*.js`.

## Lancer en mode démo

Ouvrez `index.html` dans un navigateur (double-clic), ou servez le dossier :

```bash
python3 -m http.server 8080   # puis http://localhost:8080
```

- Code de connexion de démonstration : **482913**
- `index.html?scenario=erreur` simule un échec de lecture (OCR illisible)
- `conseiller.html` : n'importe quel e-mail valide et un mot de passe non vide
- Les données de démo sont gardées dans le `localStorage` du navigateur (videz-le pour repartir de zéro)
- Courriers d'honoraires 2027 (données fictives, aucun vrai client) : `index.html?ecran=resultat-courrier` (écran résultat avec la carte du courrier et le coupon),
  `?ecran=espace-courrier` (« Mes diagnostics » avec une carte courrier et un dossier en relecture), `?ecran=relecture` (suivi d'un ancien client en attente de validation) ;
  `?scenario=courrier` fait aller un dépôt d'ancien client jusqu'au bout avec une carte courrier. Dans l'espace conseillers, l'onglet « Chartes d'honoraires » est alimenté
  par six courriers fictifs (« SOCIETE EXEMPLE … ») et plusieurs dossiers d'anciens clients dans des états différents (suggéré, confirmé, aucun, envoyé avec réponse).
- Honoraire 2027 calculé (données fictives) : dans `conseiller.html`, cinq dossiers montrent chacun un état du bloc « Honoraire 2027 calculé » et la colonne « Charte » à « calculée » :
  `JPO-1612-027` (Société Exemple Kappa, **calculé** sur le chiffre d'affaires exact saisi, 1 250 000 F par an), `JPO-1612-028` (Ets Exemple Lambda, **calculé avec le minimum** de 60 000 F, lu dans les documents),
  `JPO-1612-029` (Groupe Exemple Mu, ancien client sans courrier, **sur devis** au-delà de 200 M F), `JPO-1612-030` (Entreprise Exemple Nu, **à calculer**, aucun chiffre d'affaires trouvé),
  `JPO-1612-031` (Cabinet Exemple Xi, **à calculer**, écart entre le chiffre saisi et celui des documents). Dans « Compléter le dossier », le champ « Chiffre d'affaires exact » est modifiable ;
  après enregistrement d'un dossier « à valider », il repasse « à compléter » (rapport à régénérer), le bloc disparaît (comme sur le serveur) et « Générer le rapport » recalcule l'honoraire
  (barème de démonstration dans `API.admin.honoraireDemo`, `assets/js/api.js`).
  Deux dossiers d'anciens clients montrent l'honoraire actuel : `JPO-1612-032` (Société Exemple Omicron : chiffre d'affaires de 5 M F, honoraire actuel de 100 000 F par mois, le calcul à 1 % donne 60 000 F par an,
  donc **à calculer, motif `INFERIEUR_ACTUEL`**) et `JPO-1612-033` (Ets Exemple Pi : **calculé**, avec la ligne « Honoraire actuel » de 480 000 F par an).
  Côté visiteur, `index.html?ecran=etape-2` montre le champ facultatif juste sous la tranche de chiffre d'affaires, et `?ecran=etape-2-client` (ancien client) ajoute le champ « Honoraire que vous payez aujourd'hui au cabinet ».

## Brancher la backend

1. Dans `config.js` : `mock: false` et `apiBase` vers l'API (par défaut `/api`).
2. Le plus simple : servir ce dossier par FastAPI, sur la même origine (pas de CORS à gérer) :

```python
from fastapi.staticfiles import StaticFiles
app.mount("/", StaticFiles(directory="front", html=True), name="front")  # après les routes /api
```

3. Les jetons sont envoyés en `Authorization: Bearer <token>`. Pour le flux SSE (EventSource ne permet pas
   d'en-tête), le jeton est ajouté en `?token=…` (désactivable avec `sseWithToken: false` si vous utilisez un cookie).

## Contrat API attendu par le front

Toutes les routes sont appelées depuis `assets/js/api.js`. Si la backend utilise d'autres noms de champs,
adaptez la fonction `normalize()` (visiteur) ou `fromApi()` dans `app-conseiller.js` plutôt que les écrans.

### Connexion visiteur par code e-mail (nouveau, absent de la spec v2.0)

| Méthode | Route | Corps | Réponse |
|---|---|---|---|
| POST | `/api/auth/code` | `{ "email" }` | `{ "expires_in": 600, "resend_after": 30 }` · 429 si trop de demandes |
| POST | `/api/auth/verify` | `{ "email", "code" }` | `{ "token", "email" }` · 401 `{ "detail", "essais_restants" }` · 410 si expiré |
| POST | `/api/auth/logout` | — | `{}` |

Règles affichées à l'écran : code à 6 chiffres, valable 10 minutes, 3 essais, renvoi après 30 s.

### Diagnostics (visiteur connecté)

| Méthode | Route | Détail |
|---|---|---|
| POST | `/api/fichiers` | `{ "fichiers": [{ "nom", "taille", "categorie" }] }` (jusqu'à 10, CSV/XLSX/PDF, 20 Mo par fichier, 50 Mo au total ; appelé seulement si le visiteur dépose des fichiers). Quotas vérifiés AVANT l'envoi. Réponse `{ "fichiers": [{ "id", "chemin", "jeton", "type" }] }` ; chaque fichier part ensuite dans Supabase Storage par `storage.from('documents').uploadToSignedUrl(chemin, jeton, fichier)` (seule voie de dépôt). Erreurs : 401, 413, 422, 429 |
| POST | `/api/diagnostics` | JSON : champs ci-dessous + `documents: [{ "id", "type" }]` (identifiants reçus de `/api/fichiers`). Réponse `{ "job_id", "reference", "a_completer", "elements_manquants" }`. Erreurs gérées : 401, 422, 429 |
| GET | `/api/diagnostics/{id}/sse` | flux d'avancement (voir plus bas) |
| GET | `/api/diagnostics/{id}` | résumé du diagnostic (champs ci-dessous) |
| GET | `/api/diagnostics/{id}/pdf` | `{ "url" }` — lien signé valable 7 jours |
| GET | `/api/diagnostics/{id}/planning` | planning des obligations 2027 (Word) : `{ "url", "format": "docx" }` ; 404 s'il n'existe pas ou tant que le conseiller n'a pas validé l'envoi. Annoncé par `planning_disponible` dans le résumé |
| GET | `/api/diagnostics/{id}/planning.ics` | agenda des échéances 2027 (une date par échéance, rappels 7 jours et 1 jour avant), même condition |
| GET | `/api/me/diagnostics` | liste des diagnostics de l'e-mail connecté (tableau ou `{ "items": [...] }`) |
| GET | `/api/diagnostics/{id}/charte` | courrier d'honoraires 2027 du dossier (Word `.docx`, flux binaire) ; 404 tant que le dossier n'est pas envoyé ou sans courrier confirmé |
| POST | `/api/diagnostics/{id}/charte/reponse` | `{ "code" }` (code du coupon) → `{ "ok": true, "reponse": { "code", "libelle", "le" } }` ; la réponse peut être changée ; 409 si le courrier n'est plus disponible, 422 si le code est inconnu |
| POST | `/api/diagnostics/{id}/rappel` | demande de rappel après un échec de lecture |
| GET | `/api/entretiens/creneaux?jour=2026-12-16` | `{ "pris": ["09:30", "10:30"] }` |
| POST | `/api/diagnostics/{id}/entretien` | `{ "jour", "heure" }` |
| POST | `/api/me/invitation/envoi` | renvoie l'invitation par e-mail |
| GET | `/api/me/invitation.ics` | fichier agenda |
| DELETE | `/api/me` | suppression des données (droits ARTCI) |

**Champs envoyés par le formulaire** (mise à jour du 9 décembre 2026 : 6 étapes, rien d'obligatoire hors identité du dossier,
téléphone, jours de visite et consentement). Les définitions des listes de réponses sont dans `assets/js/formulaire-k.js`
(partagé avec l'espace conseillers) et doivent rester celles que valide `backend/app/schemas.py` :
- Identité : `raison_sociale`, `ncc` (facultatif), `secteur`, `effectif`, `commune` (facultatif), `contact_nom`, `contact_email` (celui de la connexion),
  `contact_telephone`, `type_client` (`PROSPECT` | `ACTUEL` = adhérent du centre de gestion | `REACTIVER` = client du cabinet),
  `jour_evenement` (premier jour) et `jours_visite` (`2026-12-16` | `-17` | `-18`), `creneau_entretien` (`{ "jour", "heure" }`, facultatif).
- Activité : `forme_juridique` (`EI` | `SARL` | `SA_SAS` | `AUTRE`), `tranche_ca` (`MOINS_50` | `50_200` | `200_500` | `PLUS_500`),
  `ca_exact` (**facultatif**, entier en F CFA entre 1 et 10 000 000 000 000, absent s'il est vide ; ne change jamais `elements_manquants`), `regime_fiscal` (`TEE` | `RME` | `REEL_SIMPLIFIE` | `REEL_NORMAL` | `NE_SAIT_PAS`), `factures_mois` (`MOINS_50` | `50_200` | `PLUS_200`),
  `activite` (cases `etablissements`, `detail`, `expatries`, `classee`, `marches`, `import_export`, `tva_exoneree`), `tva_exoneree` (`true` | `false`).
  Le champ « Chiffre d'affaires exact de l'an dernier (F CFA) » (aide : « Facultatif. Si vous déposez votre bilan, nous le lisons dedans. ») affiche les milliers pendant la frappe (« 125 000 000 »),
  accepte espaces et espaces insécables, refuse tout sauf les chiffres (message lisible, saisie conservée), 14 chiffres au plus. Le serveur le rapproche du chiffre d'affaires lu dans le bilan (voir « Honoraire 2027 calculé »).
  Il n'est pas gardé dans le brouillon local de l'appareil. Définition partagée : `CheckupFormulaire.CA_EXACT` (`formulaire-k.js`).
- Honoraire actuel (**facultatif, anciens clients seulement** : `type_client` `ACTUEL` ou `REACTIVER`) : `honoraire_actuel` `{ "montant": entier de 1 à 100 000 000 000 (F CFA HT), "periode": "M" | "A" }`, `M` par mois (défaut du champ),
  `A` par an ; absent si le montant est vide, jamais envoyé quand le type de client est autre (champ masqué), sans effet sur `elements_manquants`. Libellé « Honoraire que vous payez aujourd'hui au cabinet (F CFA HT) » + liste « par mois » / « par an »,
  aide « Facultatif. Il nous aide à vérifier votre honoraire 2027. », mêmes séparateurs de milliers et mêmes contrôles que `ca_exact` (12 chiffres au plus). Définition : `CheckupFormulaire.HONORAIRE_ACTUEL` (`formulaire-k.js`).
- Obligations : `fne` (`ACTIVE` | `EN_COURS_ACTIVATION` | `NON_ACTIVE` | `NON_APPLICABLE` | `NON_DISPONIBLE`), `statut_dgi`, `statut_cnps`,
  `statut_cmu` (`A_JOUR` | `EN_RETARD` | `NON_DISPONIBLE`), `obligations` : `{ code: FAIT | PAS_FAIT | NE_SAIT_PAS | PAS_CONCERNE }` pour les 20 codes
  (`it_*`, `mairie_*`, `greffe_*`, `commerce_*`, `pme_agrement`, `industrie_autorisation`, `ciapol_*`, `douane_*`, `artci_declaration`).
  Les questions ITS et DISA ne sont plus posées. « Je ne sais pas » des statuts est transmis comme `NON_DISPONIBLE` (le serveur le range en `NE_SAIT_PAS`).
  Pour les secteurs exemptés de FNE, la question n'est pas posée et `fne = NON_APPLICABLE`.
- Financement : `financement` `{ credit (NON|OUI), mensualite, besoin (NON|TRESORERIE|EQUIPEMENT|MARCHE|AUTRE), montant, factures_attente (NON|OUI) }`.
- Cap 2027 : `cap_2027` `{ categorie, phrase (200 caractères) }`.
- Chiffres saisis à la place de documents (facultatif) : `saisie_manuelle` `{ "N": { "CA": …, … }, "N1": { … } }` en F CFA, 19 postes
  (`CA ACH PER AUT DOT FIN IMP IMM STK CLI TRA CAP EMP FOU FIS SOC ASS AUD DEC`) ; une case vide est ignorée. Les dettes d'exploitation
  sont détaillées pour le calcul du BFR du rapport (réunion du 10 décembre) : `FIS` dettes fiscales, `SOC` dettes sociales, `ASS` sommes dues aux associés,
  `AUD` autres dettes (`SOC`, `ASS` et `AUD` sont facultatifs ; sans eux le BFR retombe sur une ligne « dettes fiscales et sociales »).
- Avis : `avis` (clients actuels : notes, points forts et à améliorer, attentes 2027, accord de recontact) ou `attentes` (prospects) ; ils ne figurent pas dans le rapport.
- `consentement_artci` (`true`) et `documents` (liste, **peut être vide**).

**Dépôt incomplet.** Sans fichier ni chiffre, ou avec une question restée sans réponse parmi la forme juridique, la tranche de chiffre d'affaires,
les factures par mois, les obligations, le financement et le cap 2027 (« Je ne sais pas » est une réponse), la réponse du POST contient
`a_completer: true` et `elements_manquants[]` ; le dossier passe en `A_COMPLETER` (affiché « À compléter » dans « Mes diagnostics »),
aucun rapport n'est envoyé au client : un collaborateur complète le dossier, génère le rapport, le relit et valide l'envoi.

**Flux SSE** : chaque message `data:` est un JSON
`{ "etape": "LECTURE" | "MAPPING_IA" | "CALCUL" | "INTERPRETATION" | "PDF" | "ENVOYE" | "ERREUR", "progression": 0-100, "message": "texte affiché", "niveau": "" | "ok" | "erreur" }`.
Le front ferme le flux sur `ENVOYE` ou `ERREUR`, puis appelle `GET /api/diagnostics/{id}`.

**Résumé d'un diagnostic** (utilisé par l'écran Résultat et « Mes diagnostics ») :
`job_id`, `reference`, `entreprise`, `statut`, `progression`, `created_at`, `score_performance`, `grade_performance`,
`score_conformite`, `grade_conformite`, `couverture_pct`, `indicatif`, `verdict`, `points_forts[]`, `points_a_traiter[]`,
`alerte_principale`, `plan_action[] { priorite, action, delai, module }`, `entretien` (heure réservée ou null),
`charte` (courrier d'honoraires 2027 : `null` ou objet décrit dans « Courriers d'honoraires 2027 » ci-dessous).

**Dossier d'un ancien client en attente de validation.** Les anciens clients (`ACTUEL`, `REACTIVER`) passent tous par la validation d'un collaborateur : tant que le dossier
n'est pas validé, le résumé reste en `statut: "PDF"`, `progression: 95`, `rapport_disponible: false` et le flux se termine sur « Rapport généré · en attente de la validation… ».
Le front l'affiche comme « en relecture » (suivi : 5e étape « Relecture » ; « Mes diagnostics » : badge « En relecture » avec le texte « Votre dossier est en cours de relecture
par votre collaborateur. Vous le recevrez par e-mail, avec votre courrier d'honoraires 2027 le cas échéant. »). Le résumé ne contient pas le type de client : le front reconnaît ce cas par
`statut === "PDF"` avec `progression >= 95` (ou par les drapeaux optionnels `en_relecture` / `a_valider` s'ils existent) et garde en mémoire locale (`ck_anciens`) les dossiers déposés
par un ancien client. Un champ explicite (`type_client` ou `ancien_client`, plus `en_relecture`) rendrait ce repérage inutile.

### Espace conseillers (JWT)

| Méthode | Route | Détail |
|---|---|---|
| POST | `/api/admin/login` | `{ "email", "password", "code"? }` → `{ "token", "role" }` (code TOTP si activé pour le compte ; jeton conservé en sessionStorage, 4 h) |
| GET | `/api/admin/diagnostics?jour=2026-12-16` | liste du jour, rechargée toutes les 10 s |
| GET | `/api/admin/diagnostics/{id}/pdf` | `{ "url" }` |
| GET | `/api/admin/diagnostics/{id}/planning` | `{ "url" }` — planning 2027 du dossier, lisible avant la validation (`planning_disponible` dans la liste et le détail) |
| POST | `/api/admin/diagnostics/{id}/renvoyer` | renvoi de l'e-mail |
| POST | `/api/admin/diagnostics/{id}/relancer` | relance d'un traitement en erreur |
| POST | `/api/admin/diagnostics/{id}/entretien-realise` | |
| POST | `/api/admin/diagnostics/{id}/rappel-effectue` | |
| GET | `/api/admin/diagnostics.csv?jour=…` | export |
| GET | `/api/admin/diagnostics/{id}` | détail : en plus, `formulaire` (sans contact), `formulaire_origine`, `champs_completes[] { champ, ancienne, nouvelle, par, le }`, `documents[] { id, type, nom, taille, ajoute_par, cree_le }`, `saisie_manuelle`, `satisfaction`, `valide_par`, `valide_le`, `journal`, `audit` ; `formulaire.ca_exact` (entier ou absent), `formulaire.honoraire_actuel` (`{ montant, periode }` ou absent ; repli sur `reponses.honoraire_actuel`), `honoraire_calcule` (voir « Honoraire 2027 calculé ») |
| GET | `/api/admin/diagnostics?statut=A_COMPLETER` ou `A_VALIDER` | filtres de la liste (« À compléter », « À valider ») |
| PATCH | `/api/admin/diagnostics/{id}/reponses` | `{ "reponses": { …clés du dépôt… }, "saisie_manuelle": { "N": {…}, "N1": {…} } }` : fusion avec l'existant ; `''` ou `null` efface une réponse ou un montant (`"ca_exact": 125000000` pose le chiffre d'affaires exact, `"ca_exact": null` l'efface ; `"honoraire_actuel": { "montant": 100000, "periode": "M" }` pose l'honoraire actuel, `null` l'efface) ; chaque changement est tracé (`champs_completes` et journal d'audit), les réponses d'origine restent conservées. Sur un rapport déjà généré, le dossier repasse « à compléter » |
| POST | `/api/admin/diagnostics/{id}/documents` | multipart, champ `fichiers` (un ou plusieurs) : mêmes contrôles que le dépôt du visiteur ; 4,5 Mo par requête sur Vercel |
| POST | `/api/admin/diagnostics/{id}/generer` | génère le rapport (jusqu'à 5 minutes) sans l'envoyer : le dossier passe « à valider » |
| POST | `/api/admin/diagnostics/{id}/valider-envoi` | le conseiller a relu : le rapport part chez le client et au cabinet |
| GET | `/api/admin/satisfaction?jour=&type_client=&offre=&collaborateur=` | `{ synthese, reponses, alertes }` (onglet « Satisfaction ») |
| GET | `/api/admin/satisfaction.csv` | export Excel (conseillers) |
| GET | `/api/admin/chartes` | catalogue des courriers d'honoraires : `{ "chartes": [ … ] }` (onglet « Chartes d'honoraires ») |
| POST | `/api/admin/chartes/import` | multipart, champ `fichiers` (plusieurs `.docx` ou `.zip`) → `{ "importes": [{ reference, raison_sociale, statut: "cree" \| "mis_a_jour", alertes[] }], "ignores": [{ nom, motif }] }`. Le front envoie par lots de 4 Mo au plus (limite de 4,5 Mo par requête sur Vercel) ; un fichier seul de plus de 4,3 Mo n'est pas envoyé (motif affiché) |
| PATCH | `/api/admin/chartes/{id}` | `{ "ncc"?, "email"? }` (NCC : 7 chiffres et une lettre ; seuls les champs modifiés sont envoyés) |
| GET | `/api/admin/chartes/{id}/fichier` | courrier Word du catalogue |
| PUT | `/api/admin/diagnostics/{id}/charte` | `{ "action": "confirmer", "catalogue_id" }` \| `{ "action": "aucune" }` \| `{ "action": "reinitialiser" }` → vue admin du dossier (statut et `charte` à jour) ; un dossier « à valider » ou terminé repasse « à compléter » (rapport à régénérer, page 5) ; 409 s'il est déjà envoyé |
| GET | `/api/admin/diagnostics/{id}/charte/fichier` | courrier Word rattaché au dossier |

Écriture réservée au rôle `conseiller` ; le rôle `lecture` consulte seulement.

Champs lus pour chaque ligne : `id`, `reference`, `nom_reel`, `type_client`, `secteur`, `effectif`, `created_at`, `statut`
(dont `A_COMPLETER` et `A_VALIDER`), `a_valider`, `mode_donnees` (`fichiers` | `saisie` | `mixte`), `elements_manquants[]`,
`score_performance`, `score_conformite`, `couverture_pct`, `indicatif`, `entretien`, `entretien_realise`, `rappel_effectue`,
`alertes[] { niveau, texte }`, `plan_action[] { priorite, action, module }`, `erreur`, `charte` (voir ci-dessous), `honoraire_calcule` et, s'il est exposé, `ca_exact` (voir « Honoraire 2027 calculé »).

`POST /api/admin/diagnostics/{id}/valider-envoi` renvoie **409** `charte_a_traiter` (dans `detail`, en texte ou en objet `{ code, message }`) quand le dossier est un ancien client dont le courrier
est encore « suggéré » ou « non trouvé » : le front affiche « Courrier d'honoraires à traiter » et recharge le dossier. Le bouton « Valider l'envoi » est de toute façon désactivé (avec explication) dans ce cas.

**Un dossier incomplet ne reçoit pas de rapport tant que le cabinet ne l'a pas validé** : côté visiteur, `A_COMPLETER` et `A_VALIDER`
s'affichent « en cours » (ni scores, ni lien du rapport, ni réservation d'entretien).

## Courriers d'honoraires 2027 (chartes)

Vingt-cinq courriers individuels (références `DCK/HON-2027/n°001…`) sont importés dans un catalogue, rattachés aux dossiers d'anciens clients (`ACTUEL`, `REACTIVER`), confirmés par un
collaborateur, puis envoyés avec le rapport et le planning 2027 lors de « Valider l'envoi ». Le client peut répondre en ligne avec le coupon du courrier.

**Espace conseillers.**
- Onglet « Chartes d'honoraires » : import multiple (`.docx`/`.zip`) avec résultat (créés, mis à jour, ignorés avec motif) et `alertes` mises en évidence (ambiguïtés à faire relire),
  catalogue (réf., société, interlocuteur, type, honoraire actuel → 2027 ou formules A/B, date d'effet, socle, NCC et e-mail modifiables, dossiers rattachés, téléchargement).
  Le rôle `lecture` voit tout sans pouvoir importer ni modifier.
- Bloc « Courrier d'honoraires 2027 » dans le tiroir du dossier et dans « Compléter le dossier », pour tout dossier dont `charte` n'est pas nul : statut, identité du courrier proposé,
  alertes, boutons « Confirmer ce courrier », « Choisir un autre courrier » (candidats puis catalogue), « Aucun courrier pour ce client », « Réinitialiser », « Voir le courrier »,
  réponse du client au coupon. Après un changement sur un dossier déjà généré : « Régénérez le rapport pour mettre à jour la page 5 ».
- « Valider l'envoi » est désactivé tant qu'un ancien client a un courrier `SUGGEREE` ou `NON_TROUVEE`.
- Liste : colonnes « Charte » (établie / suggérée / aucune / non trouvée / —) et « Réponse », filtre « Courrier à traiter ». L'export CSV reste celui du serveur.

**Objet `charte` d'une vue admin** (liste et détail ; `null` pour un prospect) : `ancien_client`, `statut` (`SUGGEREE` | `CONFIRMEE` | `AUCUNE` | `NON_TROUVEE`),
`methode` (`EMAIL` | `NCC` | `NOM` | `MANUEL` | `null`), `score` (0 à 1), `catalogue_id`, `reference`, `raison_sociale`, `attention` (facultatif ; sinon l'interlocuteur est lu dans le catalogue),
`type_courrier` (`HAUSSE` | `MAINTIEN` | `PROPOSITION` | `FORMULES`), `honoraire_actuel`, `honoraire_2027`, `formules[] { code, libelle, montant }`, `date_effet`, `alertes[]`,
`candidats[] { id, reference, raison_sociale, score }`, `coupon[] { code, libelle }`, `reponse` (`null` ou `{ code, libelle, le }`).

**Entrée du catalogue** (`GET /api/admin/chartes`) : `id`, `reference`, `numero`, `raison_sociale`, `attention`, `type_courrier`, `honoraire_actuel`, `honoraire_2027`, `formules[]`, `date_effet`,
`socle` (`OFFERT` | `INCLUS` | `NON_PRECISE`), `alertes[]`, `ncc`, `email`, `nom_fichier`, `dossiers[]` (références des dossiers rattachés).

**Site visiteur.** Quand le résumé porte `charte` (dossier envoyé, courrier confirmé : `{ disponible: true, reference, objet, type_courrier, honoraire_actuel, honoraire_2027, formules[],
date_effet, date_reponse, coupon[], reponse }`), l'écran résultat et « Mes diagnostics » affichent la carte « Votre courrier d'honoraires 2027 » : références, honoraire actuel → 2027
(ou formules A/B), date d'effet, réponse attendue avant le 15 janvier 2027, bouton « Télécharger mon courrier » et un bouton par entrée de `coupon` (libellés affichés tels quels).
La réponse part par `POST /api/diagnostics/{id}/charte/reponse` et peut être changée. Aucune carte quand `charte` est nul.

**Codes de coupon** : `accepte` (« J'accepte… »), `pris_connaissance` (« J'ai pris connaissance… et les accepte »), `entretien` (« Je souhaite un entretien… »), `formule_a` (« Je retiens la formule A… »), `formule_b` (« …formule B… »).
Le serveur fournit les libellés ; le front n'en code aucun.

## Honoraire 2027 calculé (hors des 25 courriers)

Un client qui n'a pas de courrier d'honoraires confirmé reçoit dans son rapport l'honoraire 2027 calculé par le serveur : 1 % du chiffre d'affaires, minimum 60 000 F par an, au-delà de 200 M F sur devis.
Le front ne calcule rien en mode réel : il affiche l'objet `honoraire_calcule` des vues admin (liste et détail). Il est `null` quand un courrier est confirmé (le courrier prime), quand le rapport n'est pas encore généré, ou quand le rapport est à régénérer (réponses modifiées depuis) ;
le bloc n'apparaît alors pas.

**Objet `honoraire_calcule`** : `statut` (`CALCULE` | `SUR_DEVIS` | `A_CALCULER`), `motif` (`null` | `ECART` | `ABSENT` | `INFERIEUR_ACTUEL`), `source` (`null` | `DECLARE` | `DOCUMENTS` | `SAISIE`), `ca` (chiffre d'affaires retenu),
`ca_documents`, `ecart_pct`, `annuel`, `mensuel`, `minimum_applique`, `taux`, `minimum`, `plafond`, `titre`, et, depuis l'avenant du 17 décembre, `actuel_annuel`, `actuel_mensuel`, `calcule_annuel`, puis `socle_mensuel` (10 000 F, socle des applications), `total_mensuel` et `total_annuel` (honoraire + socle, renseignés si `CALCULE`). Pour le texte du motif `ECART`, le chiffre « saisi » est le `ca_exact` du dossier (`formulaire.ca_exact` du détail).
Une forme inconnue (statut hors liste) est ignorée sans erreur.

**Espace conseillers.**
- Bloc « Honoraire 2027 calculé » dans le tiroir et dans « Compléter le dossier », à côté du bloc courrier, seulement si `honoraire_calcule` n'est pas nul. `CALCULE` : chiffre d'affaires retenu, source en clair
  (`DECLARE` « Chiffre d'affaires exact saisi dans le dossier », `DOCUMENTS` « Lu dans les documents déposés », `SAISIE` « Calculé sur les chiffres saisis dans le formulaire »), barème, honoraire annuel et mensuel,
  mention « Minimum appliqué ». `SUR_DEVIS` : « Au-delà de 200 M F, honoraires sur devis ». `A_CALCULER` : motif `ABSENT` « Aucun chiffre d'affaires trouvé » ; motif `ECART` « Le chiffre d'affaires saisi (X) diffère de celui des documents (Y) de Z % »
  avec invitation à corriger puis à régénérer le rapport ; motif `INFERIEUR_ACTUEL` (le barème est plus bas que ce que le client paie déjà) : « Le calcul à 1 % (X par an) est inférieur à l'honoraire actuel (Y par an) : rien n'est affiché au client, à traiter avec lui à l'entretien »,
  X = `calcule_annuel`, Y = `actuel_annuel` (le rapport ne porte alors aucun montant). Quand `actuel_annuel` est connu, une ligne « Honoraire actuel » (par an, soit par mois) s'ajoute dans tous les statuts. L'honoraire est calculé à la génération du rapport : il disparaît dès que le dossier est modifié et revient une fois le rapport régénéré.
- « Compléter le dossier » : champ « Chiffre d'affaires exact de l'an dernier (F CFA) » dans « Activité » (même saisie que le visiteur) ; envoyé en entier, ou `null` quand le champ est vidé ; repéré « Complété par le cabinet ». Même écran : champ « Honoraire que vous payez aujourd'hui au cabinet (F CFA HT) » avec la liste « par mois » / « par an », pour tout dossier ; envoyé `{ montant, periode }`, ou `null` quand le montant est vidé.
- Liste : colonne « Charte » à « calculée » quand `honoraire_calcule` n'est pas nul et qu'aucun courrier n'est confirmé (la pastille et l'info-bulle distinguent calculé, sur devis et à calculer) ; « établie » reste réservé au courrier confirmé.
  « Valider l'envoi » n'est pas concerné.

## À compléter avant l'événement

- **Programme** : `K.PROG` dans `app-visiteur.js` (programme du 26/11/2026, « indicatif » tant que la direction n’a pas validé ; panel 2 et intervenants à confirmer).
- **Code QR de l'invitation** : dessin décoratif ; à remplacer par un vrai QR fourni par la backend.
- **Police « Journées »** : la charte utilise Amsterdam (police commerciale). En attendant, « Mrs Saint Delafield »
  est utilisée. Pour l'intégrer : ajoutez le fichier dans `assets/fonts/` et un `@font-face { font-family: Amsterdam; src: url(../fonts/amsterdam.woff2) }` en tête de `jpo.css`.
- **Créneaux d’entretien** (45 min) : `K.SLOTS` côté front et `backend/app/evenement.py` côté serveur, à garder identiques.
- **rapport.html** sert de modèle visuel pour `templates/rapport.html.j2`. WeasyPrint ne gère pas `conic-gradient` :
  les anneaux de score doivent y être générés en SVG (comme prévu dans la spec, section 11).

## Navigateurs

Chrome, Edge, Firefox, Safari récents (2022+). Mise en page adaptée au mobile.
Les animations respectent le réglage « réduire les animations » du système.
