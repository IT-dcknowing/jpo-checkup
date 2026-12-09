# Check-up 360 (JPO DC-KNOWING) — formulaires, workflow, logiques et exemple de rapport

*Document de référence rédigé le 9 décembre 2026 à partir du code du dépôt : site (`checkup360-front/`), API (`backend/app/`), moteur de scores (`moteur_rapport.py`), rédaction du rapport (`word/generer_rapport.py`), base et e-mails (`supabase/`). Les rapports d'exemple du § 7 ont été **régénérés avec le moteur actuel** et sont identiques à ceux du dossier `exemples/`. Pour le détail de l'IA, voir `docs/IA_FONCTIONNEMENT.md`.*

---

## 1. Le parcours en un coup d'œil

```
VISITEUR                                  SERVEUR (FastAPI sur Vercel + Supabase)
────────                                  ───────────────────────────────────────
1. Accueil (info, programme, notice)
2. E-mail  ──────────────────────────────▶ code à 6 chiffres envoyé (Supabase Auth)
3. Code reçu ────────────────────────────▶ session ouverte (pas de mot de passe)
4. Formulaire en 6 étapes
   Entreprise · Vous · Fiscalité · Obligations · Documents · Vérification
5. « Lancer mon diagnostic » ────────────▶ contrôle des fichiers, envoi, création du dossier (JPO-2026-NNNN)
6. Écran de suivi en direct ◀──────────── lecture → analyse IA → calcul → rapport → e-mail
7. Résultat : 2 scores, points forts/à traiter, premières actions
8. Rapport Word (e-mail + « Mes diagnostics ») ; réservation d'un entretien de 45 min
9. J-1 : e-mail de rappel · +24 h : fichiers bruts supprimés · +30 j : rapport supprimé
```

Trois acteurs : le **visiteur** (site `index.html`), le **conseiller** (espace `conseiller.html`) et le **système** (tâches planifiées).

---

## 2. Le site visiteur : tous les écrans et formulaires

### 2.1 Accueil

| Bloc | Contenu |
|---|---|
| En-tête | Logo DC-KNOWING · **Programme** · **S'inscrire à l'événement** (lien Luma `luma.com/adx35b73`) · **Mes diagnostics** (avec compteur) · bouton son · **Faire mon diagnostic** · e-mail de la session et **Déconnexion** une fois connecté |
| Accroche | « Le cabinet DC-KNOWING vous invite aux Journées Portes Ouvertes » · **« Votre diagnostic Check-up 360 en 10 minutes »** · « Déposez vos documents comptables et recevez par e-mail un rapport Word de 4 pages : santé financière, conformité fiscale et sociale, plan d'action priorisé et orientation à 12 mois. » |
| Boutons | Faire mon diagnostic · S'inscrire à l'événement · Comment ça marche ? · « Déjà fait votre diagnostic ? Retrouver mes diagnostics » |
| Rassurances | Données anonymisées avant analyse · Rapport en 10 minutes maximum · Entretien avec un conseiller |
| Aperçu | Exemple de page 1 du rapport (Performance 50 C, Conformité 75 B, graphique « Pour 100 FCFA vendus ») |
| Dates et lieu | Mercredi 16 décembre 08h30 · Jeudi 17 10h30 · Vendredi 18 08h30 · Siège du cabinet DC KNOWING, Cocody Riviera 2, Collège André Malraux |
| Le parcours | « Trois étapes, sans rendez-vous » : **01** Identifiez-vous par e-mail (code à 6 chiffres, pas de mot de passe) · **02** Répondez et déposez vos fichiers (6 étapes courtes, puis balance, compte de résultat ou bilan en CSV, XLSX ou PDF) · **03** Recevez votre rapport (Word de 4 pages par e-mail et dans « Mes diagnostics », puis entretien individuel) |
| Ce que vous recevez | Cartes **Page 1** Synthèse · **Page 2** Santé financière · **Page 3** Trésorerie et obligations · **Page 4** Plan d'action |
| Confidentialité | « Vos chiffres restent les vôtres » + boutons *Lire la notice d'information* et *Commencer* |
| Écosystème | La Suite Flow : Flow Sell, Flow RH, Flow Compta, Flow Legal, Flow Task |
| Pied de page | Téléphones 27 22 42 14 43 / 07 67 13 19 93 · portaildck.dc-knowing.com · infos@dc-knowing.com · lien « Accès équipe DC-KNOWING » vers l'espace conseiller |

### 2.2 Connexion par code (sans mot de passe)

| Étape | Champ ou action | Règles |
|---|---|---|
| 1 | **E-mail professionnel** (placeholder `direction@entreprise.ci`) | Format d'e-mail valide. Bouton **Recevoir mon code**. Trop de demandes → « Patientez une minute ». |
| 2 | **Code à 6 chiffres** (saisie numérique, collage possible) | Le code expire après **10 minutes**. **3 essais** (« Il vous reste N essais »). Code expiré → « Demandez un nouveau code ». Bouton **Renvoyer** avec compte à rebours (60 s). Lien *modifier* pour changer d'adresse. |
| 3 | Connexion réussie | Selon l'intention : on enchaîne sur le formulaire (« Commençons votre diagnostic ») ou sur *Mes diagnostics*. |

Technique : Supabase Auth, code à usage unique envoyé par e-mail (objet « Votre code d'accès — Check-up 360 DC-KNOWING »), compte créé à la première connexion. L'e-mail de la session sert ensuite **d'unique adresse de contact** : il n'est jamais ressaisi dans le formulaire.

### 2.3 Le formulaire en 6 étapes

Tous les champs sont obligatoires sauf mention. Un **brouillon** est enregistré dans le navigateur (le consentement n'y est jamais stocké). Les boutons : **Précédent**, **Continuer**, **Quitter** (avec confirmation) ; à droite, la carte « Votre dossier » (entreprise, secteur, visite, entretien, e-mail, fichiers) et « Après l'envoi : ≈ 5 min 30 ».

#### Étape 1 — Votre entreprise
*« Ces informations identifient le dossier et choisissent les repères adaptés à votre secteur. »*

| Champ | Saisie | Contrôle côté site | Contrôle côté serveur |
|---|---|---|---|
| **Raison sociale** | Texte (ex. « Ivoire Négoce SARL ») | Obligatoire | 2 à 120 caractères |
| **Secteur d'activité** | Liste de 17 choix : Commerce et distribution · BTP et immobilier · Industrie et transformation · Services aux entreprises · Transport et logistique · Agriculture et agro-industrie · Hôtellerie et restauration · Santé (hors pharmacie) · Éducation et formation · Télécoms et TIC · **Banque · Assurance · Pharmacie · Station-service (carburant) · Compagnie aérienne · Concessionnaire eau, électricité ou téléphone** · Autre | Obligatoire. Les 6 secteurs en gras sont **exemptés de FNE** : la question FNE disparaît (« Secteur exempté de FNE : la question FNE ne vous sera pas posée »). | Libellé ou code connu, sinon refus |
| **Effectif** | Nombre entier (« Nombre de salariés ») | Entier ≥ 1 | 0 à 100 000 |
| **NCC** *(facultatif)* | Texte (« Numéro de compte contribuable »), mention « Masqué avant toute analyse » | — | 30 caractères au plus |

#### Étape 2 — Vous et votre visite
*« Pour vous rappeler si besoin et préparer votre visite. »*

| Champ | Saisie | Contrôle côté site | Contrôle côté serveur |
|---|---|---|---|
| **Nom et prénom** | Texte (ex. « Aïcha Koné ») | Obligatoire | 2 à 120 caractères |
| **Téléphone mobile** | Texte (ex. « 07 00 00 00 00 »). Mention : « Seulement pour le rappel d'un conseiller. » | **10 chiffres** (préfixe 225 accepté), sinon « Numéro incomplet » | 6 à 30 caractères |
| **E-mail du rapport** | Affichage seul, badge **Vérifié** | — | Toujours l'e-mail de la session |
| **Votre relation avec DC-KNOWING** | 3 boutons : *Client actuel* · *Ancien client* · *Première fois* | Obligatoire | `ACTUEL` · `REACTIVER` · `PROSPECT` |
| **Quels jours viendrez-vous ?** | Cases : Mer. 16 (08h30) · Jeu. 17 (10h30) · Ven. 18 (08h30) + bouton **Je viens les 3 jours** | Au moins un jour. Mention : « cocher vos jours ne vaut pas inscription à l'événement ». | Jours de l'événement uniquement |
| **Votre entretien individuel** *(facultatif)* | Créneaux de 45 minutes par jour coché (voir § 5.8). Retoucher un créneau l'annule. Créneaux complets grisés. | Si aucun créneau libre sur vos jours : « Plus de place sur vos jours : cochez un autre jour. » | Créneau valide et dans vos jours ; s'il vient d'être pris, le dépôt réussit quand même et le visiteur en choisit un autre depuis son résultat |

#### Étape 3 — Votre fiscalité
*« Nous vérifions que votre régime correspond à votre chiffre d'affaires. "Je ne sais pas" est accepté. »*

| Champ | Options | Remarques |
|---|---|---|
| **Régime fiscal déclaré** | TEE (entreprenant) · RME · Réel simplifié · Réel normal · Je ne sais pas | Repères affichés : *CA HT : TEE 5–50 M · RME 50–200 M · Réel simplifié 200–500 M · Réel normal > 500 M* |
| **Facture normalisée électronique (FNE)** | Activée · Activation en cours · Non activée · Je ne sais pas | **Masqué** pour les 6 secteurs exemptés : le badge « FNE : non applicable, secteur exempté » s'affiche. |
| **Votre activité est-elle exonérée de TVA ?** | Oui · Non | Sert au calcul des délais de paiement (TTC ou HT). |

#### Étape 4 — Vos obligations déclaratives
*« Une réponse par ligne. Elles alimentent votre score de conformité. »* Chaque ligne a trois choix : **À jour · En retard · Ne sait pas**. Bouton raccourci : **Tout est à jour**.

| Ligne | Libellé complet |
|---|---|
| DGI | Déclarations fiscales |
| CNPS | Cotisations sociales |
| ITS | Impôt sur traitements et salaires |
| CMU | Couverture maladie universelle |
| DISA | Déclaration individuelle des salaires annuels |

Les 5 lignes doivent être renseignées (« Ne sait pas » est accepté).

#### Étape 5 — Vos documents comptables
*« Jusqu'à 10 fichiers. La balance générale suffit souvent ; à défaut, déposez tous vos journaux et relevés dans "Autres documents". »*

| Emplacement | Aide affichée |
|---|---|
| **Balance générale** *(badge Recommandé)* | « Le plus complet : il suffit souvent à lui seul. » |
| **Compte de résultat** | « Chiffre d'affaires, achats, charges et résultat. » |
| **Bilan** | « Actif, passif, trésorerie et dettes. » |
| **Autres documents** | « Plusieurs fichiers possibles : journaux de ventes, d'achats, de paie, grand livre… » (sélection multiple et glisser-déposer) |

Règles : **CSV, XLSX ou PDF** (le site accepte aussi les PDF numérisés, mais l'OCR n'est pas installé en production : voir § 8, point 8), **20 Mo par fichier**, **10 fichiers au plus** (compteur « n / 10 fichiers »), doublons refusés (même nom et même taille), au moins un fichier. Boutons *Choisir*, *Remplacer*, ✕. Conseil affiché : « Idéal : la balance générale (ou le compte de résultat et le bilan). Journaux de ventes, d'achats ou de paie et grand livre sont aussi acceptés : le diagnostic porte alors sur les parties qu'ils couvrent. » ; « CSV ou XLSX exportés de votre logiciel : lecture la plus rapide. »

#### Étape 6 — Vérifiez et lancez
Récapitulatif en 5 blocs, chacun avec un bouton **Modifier** : *Entreprise* (raison sociale, secteur, effectif) · *Vous* (nom, e-mail, visite, entretien) · *Fiscalité* (régime, FNE, TVA exonérée) · *Obligations* (les 5 statuts) · *Documents* (liste des fichiers).

Case obligatoire : **« J'accepte que DC-KNOWING traite mes documents pour produire ce diagnostic, dans les conditions de la notice d'information (loi n°2013-450, ARTCI). »** + lien *Lire la notice d'information*. Bouton final : **Lancer mon diagnostic**.

### 2.4 Notice d'information (fenêtre)

Sept points : **Finalité** (diagnostic puis préparation de l'entretien) · **Anonymisation** (raison sociale, NCC, nom, e-mail, téléphone, RIB/IBAN, et noms des clients, fournisseurs et salariés remplacés par des codes ; détail des journaux et bulletins de paie jamais transmis ; limite : dans un PDF un nom cité seul peut échapper au traitement) · **IA** (modèle Claude d'Anthropic, API payante, pas d'entraînement, conservation limitée) · **Sous-traitants** (Supabase, Vercel, Anthropic, Resend ; certains traitements hors Côte d'Ivoire) · **Sécurité** · **Conservation** (fichiers bruts supprimés dès l'analyse et au plus tard après 24 h ; diagnostic et rapport après 30 jours ; journal des accès 12 mois) · **Limites** (ni audit, ni certification, ni avis juridique). Droits : infos@dc-knowing.com · 27 22 42 14 43. Boutons *Fermer* / *J'accepte*.

> Ces formulations sont à faire valider par un juriste (voir `docs/IA_FONCTIONNEMENT.md` § 14).

### 2.5 Suivi en direct

- Titre « Nous préparons votre diagnostic », référence du dossier, entreprise et e-mail de destination.
- **Pourcentage** et barre de progression, temps écoulé, « plafond 10:00 ».
- **5 étapes** : *Lecture* (fichiers, encodage, OCR) → *Analyse* (extraction IA et contrôles) → *Calcul* (indicateurs et scores) → *Rapport* (interprétation et rapport Word) → *Envoyé* (e-mail et Mes diagnostics).
- **Flux d'avancement en direct** : les messages du serveur, horodatés (voir § 4.3).
- Colonne de droite : « Vous pouvez continuer la visite » (accès à *Mes diagnostics*), démonstrations La Suite Flow, « Le saviez-vous ? » (FNE, arrêté n°0337 du 9 mai 2025).
- **En cas d'échec** : « Lecture automatique impossible », message du serveur, e-mail d'excuse envoyé, boutons **Déposer d'autres fichiers** et **Être rappelé maintenant**.

### 2.6 Résultat

« Votre rapport est prêt » (avec confettis) : e-mail d'envoi, référence, badge de l'entretien s'il est réservé · **deux anneaux de score** (Performance, Conformité, avec grade A à D et un badge « Score indicatif » si les données sont partielles) · **Verdict** en une phrase · **Ce qui va bien** / **Ce qui doit être traité** · **Vos premières actions** (priorité, action, délai, outil Flow) · boutons **Voir le rapport**, **Télécharger le rapport**, **Réserver un créneau** (ou le créneau réservé), **Mes diagnostics** · rappel « ni audit, ni certification, ni avis juridique ».

### 2.7 Mes diagnostics

« Bonjour *prénom* » · bouton **Nouveau diagnostic** · bandeau d'inscription à l'événement.

| Bloc | Contenu |
|---|---|
| **Mes rapports** | Une ligne par dossier : entreprise, référence, date, statut, scores (anneaux), boutons *Ouvrir* / *Rapport* / *Suivre en direct* / *Redéposer*. Actualisation toutes les 5 s tant qu'un dossier est en cours. |
| **Programme de l'événement** | Onglets par jour (voir § 2.9), badge « Vous venez ce jour-là », repère « Votre diagnostic et votre entretien » |
| **Mon entretien** | Créneau réservé ou *Réserver un créneau* (réservé aux dossiers terminés), *Changer de créneau*, *Ajouter à mon agenda* (fichier .ics, et envoi par e-mail) |
| **Pour plus d'infos** | Téléphones, portail, e-mail |
| **Mes données** | Rappel des durées de conservation et bouton **Supprimer mes données** (effacement définitif des rapports, entretiens et du compte) |

Autres fenêtres : *Réserver votre entretien individuel* (choix du jour puis du créneau, « 45 minutes avec un expert (accueil compris), votre rapport en main ») · *Supprimer mes données ?* · *Se déconnecter ?* · *Quitter le formulaire ?*.

### 2.8 Espace conseiller (`conseiller.html`, non indexé)

| Élément | Contenu |
|---|---|
| **Connexion** | E-mail professionnel (ex. `prenom.nom@dc-knowing.com`), mot de passe, code à 6 chiffres de l'application d'authentification *si activé* |
| **Diagnostics du jour** | Onglets 16 / 17 / 18 décembre · **Exporter la liste** (CSV) · **Nouveau dépôt au stand** |
| **Indicateurs** | Dépôts / 15 (capacité prévue par jour) · Rapports envoyés et délai moyen · En cours · Erreurs à rappeler · Scores moyens (Performance, Conformité) |
| **Liste** | Colonnes : Heure · Entreprise · Type · Statut · Performance · Conformité · Données · Entretien · Actions. Recherche, filtre par type de client (actuels, à réactiver, prospects) et par statut. Actualisation toutes les 10 s. |
| **Détail d'un dossier** | Scores et grades, couverture des données, **Alertes** (Critique, Élevée, Moyenne, Info), **Plan d'action**, **Historique** du traitement, **Journal d'audit** |
| **Actions** | *Voir le rapport* · *Renvoyer l'e-mail* · *Marquer l'entretien réalisé* · *Relancer le traitement* (dossier en erreur) · *Noter le rappel effectué* |

Rôles : **conseiller** (toutes les actions) et **lecture** (consultation seule). Chaque consultation, export et action est journalisée. Connexion limitée : 10 essais par 15 min par adresse IP, 5 échecs par 15 min par compte ; session de 4 h dans un cookie `HttpOnly` ; mots de passe hachés ; code d'authentification (TOTP) facultatif.

### 2.9 Programme de l'événement (affiché sur le site)

| Jour | Horaires | Déroulé |
|---|---|---|
| **Mer. 16 décembre** | 08h30 – 16h30 | 08h30 Accueil · 08h45 Ouverture des JPO · 09h00 Entretiens individuels Check-up 360 (jusqu'à 12h45) · 12h45 Pause · 14h00 Entretiens (jusqu'à 16h30) |
| **Jeu. 17 décembre** | 10h30 – 17h30 | 10h30 Accueil · 11h00 Panel 1 Fiscalité 2027 · 11h45 Panel 2 Bénéficiaire effectif · 12h30 Panel 3 L'intelligence artificielle dans l'entreprise · 13h15 Déjeuner · 14h15 Entretiens (jusqu'à 17h30) |
| **Ven. 18 décembre** | 08h30 – 16h00 | 08h30 Accueil · 09h00 Ouverture · 09h10 Ce que nous avons vu en deux jours · 09h40 Deux entreprises, deux situations · 09h55 Démonstration en direct de La Suite Flow · 10h40 Témoignage client · 10h55 L'offre des JPO (valable jusqu'au 31 décembre 2026) · 11h10 Questions et prise de rendez-vous · 11h45 Clôture et cocktail · 14h00 Entretiens de rattrapage (jusqu'à 16h00) |

---

## 3. Ce que le serveur contrôle (en plus du site)

Le serveur **ne fait jamais confiance au navigateur** :

| Contrôle | Règle |
|---|---|
| Format | Extension `.csv`, `.xlsx` ou `.pdf` ; contenu vérifié (macros Excel, JavaScript dans un PDF, antivirus ClamAV si configuré) |
| Volumes | 1 à 10 fichiers · 20 Mo par fichier · 50 Mo par dépôt · 30 fichiers par heure et 200 Mo par jour et par visiteur |
| Fréquence | 5 dépôts par heure et par visiteur |
| Dépôt | Les fichiers doivent exister, appartenir au visiteur et ne pas déjà servir à un autre dossier |
| Identité | L'e-mail du dossier est **toujours** celui de la session ; consentement obligatoire |
| FNE | Pour un secteur exempté, la valeur est forcée à « non applicable » quoi que dise le formulaire |
| Jours et créneaux | Jours de l'événement, créneau dans la grille, capacité 3 entretiens par créneau |
| Propriété | Un visiteur n'accède qu'à ses propres dossiers (sinon « introuvable ») |

**Écarts entre le site et le serveur** (sans conséquence pour le visiteur, à connaître) : le site exige un effectif ≥ 1 alors que le serveur accepte 0 ; le site exige 10 chiffres au téléphone alors que le serveur accepte 6 à 30 caractères ; le NCC est limité à 30 caractères seulement côté serveur.

---

## 4. Le workflow, étape par étape

### 4.1 Séquence technique

| N° | Qui | Action | Appel |
|---|---|---|---|
| 1 | Visiteur | Demande un code, le saisit | Supabase Auth (`signInWithOtp`, `verifyOtp`) |
| 2 | Site | Demande l'autorisation d'envoi des fichiers | `POST /api/fichiers` : le serveur vérifie formats, tailles et quotas **avant** tout envoi, crée les lignes documents et renvoie un **jeton d'envoi signé par fichier** |
| 3 | Navigateur | Envoie chaque fichier directement dans le stockage privé `documents` | Supabase Storage |
| 4 | Site | Crée le dossier | `POST /api/diagnostics` → numéro **`JPO-2026-NNNN`** ; rattache les documents ; réserve l'entretien demandé ; journalise le dépôt |
| 5 | Site | Lance le traitement | `POST /api/diagnostics/{id}/traiter` (jusqu'à ~5 min ; un verrou en base empêche un double traitement) |
| 6 | Site | Suit l'avancement | `GET /api/diagnostics/{id}/journal` |
| 7 | Serveur | Pipeline (§ 4.2) | Lecture → IA → calcul → rapport → e-mail |
| 8 | Site | Affiche le résultat | `GET /api/diagnostics/{id}` |
| 9 | Visiteur | Télécharge, réserve un entretien, ajoute à l'agenda | `GET …/pdf` (lien signé de 7 jours, fichier `.docx`), `POST …/entretien`, `GET /api/me/invitation.ics` |

### 4.2 Le pipeline du serveur

| Étape (statut) | Ce qui se passe | Progression |
|---|---|---|
| **EN_ATTENTE** | Dossier créé, en attente de traitement | 5 % |
| **LECTURE** | Téléchargement des fichiers, antivirus, lecture CSV / XLSX / PDF (texte natif ; l'OCR des scans est prévu dans le code mais absent en production), pseudonymisation des tiers et anonymisation du déclarant, reconnaissance des tableaux et **totaux exacts calculés par le serveur** | 3 → 24 % |
| **MAPPING_IA** | **Un appel IA** : extraction de 20 postes comptables, puis fusion avec les totaux du serveur et contrôles de cohérence ; fichiers bruts supprimés | 24 → 45 % |
| **CALCUL** | Indicateurs, score de performance, score de conformité, alertes, résumé | 51 → 58 % |
| **RAPPORT** | Rédaction du Markdown, mise en page Word, téléversement (`.docx` et `.md`) | 72 → 88 % |
| **ENVOYE** | E-mail envoyé (lien signé de 7 jours, rapport joint) | 100 % |
| **ERREUR** | Échec : message au visiteur, e-mail d'excuse, alerte au conseiller | — |

### 4.3 Messages affichés pendant le suivi

« Fichiers reçus : N documents » → « Texte extrait (XLSX, CSV…) » → « Documents reconnus : balance, journal des ventes… » → « Totaux calculés sur vos fichiers : N postes » → « Anonymisation : vos identifiants et les noms des tiers remplacés » → « Extraction IA : confiance globale 0,88 » → « Contrôles de cohérence terminés · données exploitées 100 % » → « Indicateurs calculés (SYSCOHADA révisé) » → « Performance 50/100 (C) · Conformité 75/100 (B) » → « Rapport rédigé en langage simple » → « Plan d'action : N actions priorisées » → « Rapport Word généré · envoi de l'e-mail » → « E-mail envoyé · ajouté à Mes diagnostics ».

Si peu de postes sont lus : « Documents partiels : le rapport porte sur les parties disponibles (note indicative) ». Si l'e-mail échoue : « Rapport prêt, mais l'e-mail n'a pas pu partir : téléchargez-le ci-dessous ou dans Mes diagnostics ».

### 4.4 Les trois fins possibles

| Issue | Ce que voit le visiteur | Ce qui se passe |
|---|---|---|
| **Rapport complet** | Résultat + e-mail + *Mes diagnostics* | Cas normal |
| **Rapport partiel** (IA indisponible mais totaux exacts disponibles) | Même chose, avec « score indicatif » | Le rapport est établi sur les seuls totaux du serveur (`calcul direct (IA indisponible)`) |
| **Échec** | « Lecture automatique impossible » ou « Aucun montant comptable exploitable… » + boutons *Déposer d'autres fichiers* / *Être rappelé* | E-mail d'excuse (conseiller en copie), dossier en erreur dans l'espace conseiller |

Messages d'échec : *documents non lus de façon fiable* (« Un conseiller DC-KNOWING vous rappelle pour réaliser votre diagnostic avec vous ») · *aucun montant exploitable* (« Déposez de préférence votre balance générale, ou un journal de ventes, d'achats ou de paie ») · *incident technique* (« Un conseiller DC-KNOWING vous rappelle très vite »).

### 4.5 Reprise automatique et robustesse

- Le résultat de l'IA est **enregistré dès qu'il existe** : une reprise ne refait pas l'appel.
- **2 tentatives** au plus (`MAX_TENTATIVES`). Un traitement coupé (fonction Vercel interrompue) est relancé par le navigateur ou, si le visiteur est parti, par une tâche de reprise appelée **chaque minute** (`/api/worker`).
- Un traitement bloqué plus de 15 minutes est passé en erreur par la purge quotidienne.
- Le conseiller peut **relancer** un dossier en erreur (tant que les fichiers ou le résultat de l'IA existent) et **renvoyer** l'e-mail.

---

## 5. Les logiques métier

### 5.1 Ce qui vient du formulaire et ce qui vient de l'IA

| Source | Données | Usage |
|---|---|---|
| **Formulaire** | Régime, FNE, statuts DGI/CNPS/ITS/CMU/DISA, TVA exonérée, secteur, effectif | **Tout le score de conformité** et les statuts du rapport |
| **IA + totaux du serveur** | 20 postes du compte de résultat et du bilan | **Tout le score de performance** et les indicateurs |

Conséquence : le score de conformité est **entièrement déclaratif** (il repose sur ce que le visiteur coche), alors que le score de performance repose sur les documents.

Règles de conversion : « Ne sait pas » devient *non disponible* (0 point et mention « à vérifier ») ; pour un secteur exempté, la FNE vaut « non applicable » (25 points) ; le régime « Je ne sais pas » est traité comme non renseigné.

### 5.2 Indicateurs calculés (`moteur_rapport.py`)

| Indicateur | Formule |
|---|---|
| Évolution du CA | (CA − CA N-1) ÷ CA N-1 × 100 |
| Achats | Marchandises + matières (compte 601 et 602) |
| Marge brute | CA − achats ; en % du CA |
| **EBE** | CA − achats − personnel − autres charges ; en % du CA |
| Résultat avant impôt | EBE − dotations − charges financières + produits financiers |
| **Résultat net** | Résultat avant impôt − impôt sur les bénéfices ; en % du CA |
| **Trésorerie nette** | Trésorerie actif − trésorerie passif (découverts) |
| **Délai clients** | Créances clients ÷ (CA × 1,18) × 365 (sans TVA si exonéré : ÷ CA) |
| **Délai fournisseurs** | Dettes fournisseurs ÷ (achats × 1,18) × 365 |
| BFR | Créances + stocks − dettes fournisseurs |
| Masse salariale | Charges de personnel ÷ CA × 100 |
| **Endettement** | Dettes financières ÷ capitaux propres × 100 (si capitaux propres > 0) |
| Impôt minimum (IMF) | 0,5 % du CA TTC, plancher 3 M, plafond 35 M FCFA |
| IS théorique | 25 % du résultat avant impôt (si positif) |

Un indicateur dont une donnée manque (ou dont la confiance est inférieure à 0,60) vaut *non disponible* : il n'est jamais deviné.

### 5.3 Score de performance (sur 100)

| Bloc | Points | Barème |
|---|---|---|
| Chiffre d'affaires et croissance | 20 | Évolution ≥ 15 % : 20 · ≥ 10 % : 16 · ≥ 5 % : 12 · ≥ 0 % : 8 · ≥ −5 % : 4 · sinon 0 ; **+2** si le CA dépasse 100 M FCFA (maximum 20). Sans CA N-1, l'évolution compte pour 0 % (8 points). |
| Marge brute et EBE | 20 | Marge brute ≥ 40 % : 10 · ≥ 25 % : 7 · ≥ 15 % : 4 · sinon 1 ; EBE ≥ 20 % : 10 · ≥ 10 % : 7 · ≥ 5 % : 4 · ≥ 0 % : 2 · sinon 0 |
| Résultat net | 15 | ≥ 10 % du CA : 15 · ≥ 5 % : 11 · ≥ 2 % : 7 · ≥ 0 % : 3 · négatif : 0 |
| Trésorerie et délais | 20 | Trésorerie nette positive : 10, sinon 2 ; délai clients ≤ 30 j : 5 · ≤ 60 j : 3 · ≤ 90 j : 1 · sinon 0 ; délai fournisseurs ≥ 45 j : 5 · ≥ 30 j : 3 · sinon 1 |
| Masse salariale / CA | 10 | ≤ 20 % : 10 · ≤ 35 % : 7 · ≤ 50 % : 4 · sinon 1 |
| Endettement / capitaux propres | 15 | ≤ 30 % : 15 · ≤ 50 % : 11 · ≤ 80 % : 6 · ≤ 100 % : 3 · sinon 0 ; capitaux propres négatifs : 0 et alerte « à régulariser en priorité » |

**Grades** : **A** ≥ 80 · **B** ≥ 60 · **C** ≥ 40 · **D** < 40.
**Données partielles** : un bloc sans donnée n'est pas compté comme un mauvais résultat. Le score est ramené aux seuls points évaluables (total × 100 ÷ points évaluables) ; si moins de 60 points sont évaluables, il est marqué **« score indicatif »**.
**Alertes** : score < 40 « Performance très faible : risque critique » ; score < 60 « Performance fragile : des actions correctives sont nécessaires ».

### 5.4 Score de conformité (sur 100)

| Bloc | Points | Barème |
|---|---|---|
| Déclarations fiscales (DGI) | 25 | À jour : 25 · en retard : 8 · inconnu : 0 |
| FNE | 25 | Active ou non applicable : 25 · activation en cours : 12 · non activée : 3 · inconnu : 0 |
| Régime fiscal | 25 | Cohérent avec le CA : 25 · régime plus lourd que nécessaire : 18 · régime trop léger (incohérent) : 5 · non renseigné : 0 |
| CNPS et obligations sociales | 25 | CNPS à jour : 15, en retard : 5, inconnu : 0 ; **+ jusqu'à 10** pour ITS, CMU et DISA (proportion « à jour » parmi les statuts connus × 10) |

Mêmes grades. Un score **< 50** active le drapeau « risque de redressement ».
**Régime attendu selon le CA HT** : TEE jusqu'à 50 M · RME jusqu'à 200 M · Réel simplifié jusqu'à 500 M · Réel normal au-delà. Exception : un CA de 100 M ou plus avec le réel simplifié déclaré reste « cohérent » (option ouverte dès 100 M).
**Alertes** : FNE non activée (« obligation en vigueur depuis 2025, arrêté n°0337 du 9 mai 2025 ») · DGI en retard · CNPS en retard (« majorations de retard qui courent chaque jour ») · ITS / CMU / DISA en retard · régime incohérent ou plus lourd que nécessaire.

### 5.5 Alertes et résumé pour le visiteur et le conseiller

Niveaux, du plus grave au moins grave : **critique → élevée → moyenne → info**. Les alertes de conformité « graves » sont critiques, les autres moyennes ; une trésorerie nette négative est « élevée ». Le **résumé** visible par le visiteur contient : le verdict de son grade, jusqu'à 4 **points forts** (blocs réussis à 60 % ou plus, lignes de conformité complètes), jusqu'à 5 **points à traiter** et l'alerte principale.

### 5.6 Rédaction du rapport (`word/generer_rapport.py`)

Le texte est **entièrement écrit par des règles** (aucune IA) : des phrases en français simple, des montants dits « en mots » (« 125 millions FCFA »), des durées (« deux mois et demi »), des proportions (« près des deux tiers »).

| Page | Contenu et règles |
|---|---|
| **1 — Synthèse** | Deux scores avec une phrase selon le grade (Performance : A *Solide*, B *Saine*, C *Fragile*, D *Critique* ; ou *Note indicative*. Conformité : *Exemplaire*, *Correcte*, *Insuffisante*). « Notre avis en une phrase » assemblé selon la croissance, la rentabilité et la trésorerie. « Ce qu'il faut retenir » : activité, marge, trésorerie, obligations. « Comment lire ce rapport ». |
| **2 — Santé financière** | **Quatre indicateurs** avec feu vert, orange ou rouge : *Activité* (vert ≥ +5 %, orange ≥ 0, rouge sinon, gris sans N-1) · *Rentabilité* (vert ≥ 5 FCFA gagnés sur 100, orange ≥ 2, rouge sinon) · *Trésorerie* (rouge si négative) · *Endettement* (vert ≤ 50 %, orange ≤ 80 %, rouge au-delà ou capitaux propres négatifs). Graphique **« Pour 100 FCFA vendus, où va votre argent ? »** (affiché seulement si tous les postes sont connus et le résultat net est positif ou nul). |
| **3 — Trésorerie et obligations** | Graphique des délais clients et fournisseurs (repères 60 j et 45 j) ; si les clients paient au-delà de 60 j : « Le bon réflexe » avec le gain de trésorerie `(délai − 60) ÷ 365 × CA TTC`. Tableau des obligations (DGI, FNE, régime, CNPS/ITS/CMU/DISA) avec statut coloré et action. Encadré « Bon à savoir » (impôt minimum si supérieur à l'IS théorique ; échéances de janvier et février 2027). |
| **4 — Plan d'action** | **4 actions au plus**, dans cet ordre de priorité : (1) *Vous mettre en règle* si une obligation est en défaut · (2) *Faire payer vos clients plus vite* si délai > 60 j · (2) *Suivre votre trésorerie chaque semaine* si trésorerie négative · (3) *Gagner 2 points de marge* si résultat net < 5 % · (3) *Obtenir plus de délai de vos fournisseurs* si délai < 30 j · (3) *Alléger votre endettement* si > 80 % · à défaut *Piloter avec un tableau de bord mensuel*. Chaque action : priorité, pourquoi, comment, gain chiffré, délai, outil Flow. Puis la **feuille de route sur 12 mois** (0-3, 3-6, 6-12 mois), l'invitation à l'entretien, les contacts et la mention légale. |

Mise en page : le Markdown balisé (blocs ` ```scores `, ` ```indicateur `, ` ```graphique `, ` ```action `, `> [!AVIS]`, `===PAGE===`…, syntaxe dans `word/GUIDE_MARKDOWN.txt`) est converti en Word par `word/md_vers_word.js` (graphiques dessinés en SVG puis convertis en images). **Contrôle des 4 pages** : si LibreOffice est présent, le rapport est converti en PDF et, au-delà de 4 pages, régénéré en mode compact (niveau 1 puis 2). **Sur Vercel, LibreOffice est absent : les pages ne sont pas comptées** (écart assumé, la maquette tient en 4 pages sur les cas types).

### 5.7 Notation des entreprises, vue d'ensemble

```
Formulaire ─▶ conformité (DGI · FNE · régime · CNPS+sociales) ─────────────┐
Fichiers ──▶ IA + totaux serveur ─▶ 20 postes ─▶ indicateurs ─▶ performance ┤─▶ rapport (4 pages)
                                                         └─▶ plan d'action ─┘      + résumé web
```

### 5.8 Entretiens individuels

- **45 minutes** par entretien (10 min d'accueil, 30 min avec l'expert, 5 min de remise du rapport).
- **Créneaux** — mercredi 16 : 09h00, 09h45, 10h30, 11h15, 12h00, 14h00, 14h45, 15h30 · jeudi 17 : 14h15, 15h00, 15h45, 16h30 · vendredi 18 (rattrapage) : 14h00, 14h45.
- **Capacité** : 3 entretiens par créneau (`ENTRETIEN_CAPACITE`).
- On peut réserver **à l'étape 2** du formulaire (facultatif) ou **plus tard** depuis son résultat ou *Mes diagnostics* (dossier terminé obligatoire), et **changer** de créneau.
- Un créneau pris entre-temps n'annule pas le dépôt : le visiteur choisit un autre créneau depuis son résultat.

### 5.9 E-mails envoyés

| E-mail | Quand | Contenu |
|---|---|---|
| **Code d'accès** | À la connexion | Code à 6 chiffres valable 10 min |
| **Rapport** — « Votre diagnostic financier — Journées Portes Ouvertes DC-KNOWING » | Fin du traitement | Scores, verdict, bouton **Télécharger mon rapport** (lien signé de 7 jours), rapport Word joint, lien d'inscription à l'événement ; conseillers en copie |
| **Excuse** — « Votre diagnostic — un conseiller vous rappelle » | Échec de lecture, documents non reconnus ou incident | Explication, rappel dans la journée, conseil CSV/XLSX plutôt que PDF numérisé ; conseillers en copie |
| **Invitation** — « Votre invitation — Journées Portes Ouvertes DC-KNOWING » | À la demande du visiteur | Jours, horaires, entretien, lieu, fichier agenda `.ics` |
| **Rappel** — « Demain, *jour* — Journées Portes Ouvertes DC-KNOWING » | La veille de chaque jour de visite, à 17 h (Abidjan) | Accroche du jour, entretien s'il y en a un, programme, lieu ; un seul rappel par visiteur et par jour |

Les e-mails partent d'une fonction Supabase (`envoyer-rapport`, via Resend), limitée par visiteur et par heure ; les aperçus Vercel n'envoient pas d'e-mails (`EMAILS_PREVIEW`).

### 5.10 Tâches planifiées

| Tâche | Fréquence | Rôle |
|---|---|---|
| `/api/cron/rappels` | Tous les jours à 17 h UTC (= heure d'Abidjan) | Rappel de la veille |
| `/api/cron/purge` | Tous les jours à 03 h 17 UTC | Supprime les fichiers bruts de plus de 24 h, les dossiers de plus de 30 jours (rapports Word et Markdown inclus), les journaux d'audit de plus de 12 mois ; passe en erreur les traitements bloqués depuis plus de 15 min |
| `/api/worker` | Chaque minute | Reprend un dossier interrompu (visiteur parti) |

### 5.11 Données, conservation et droits

| Donnée | Durée |
|---|---|
| Fichiers bruts | Supprimés **dès la fin de l'analyse**, au plus tard après 24 h |
| Rapport Word et Markdown, résultats, journal du dossier, entretien | **30 jours** |
| Journal d'audit (qui a vu quoi) | 12 mois |
| Lien de téléchargement du rapport | 7 jours |

**Droit à l'effacement** : le bouton *Supprimer mes données* supprime fichiers, rapports, entretiens, profil et compte, et journalise l'action sans identifiant.
Base de données : tables `profiles`, `documents`, `rapports`, `entretiens`, `audit_logs`, `compteurs`, `quotas`, avec **sécurité au niveau des lignes** : un visiteur ne voit que ses propres lignes, les écritures sensibles sont réservées au serveur.

---

## 6. Qui voit quoi

| | Visiteur | Conseiller (rôle *conseiller*) | Conseiller (rôle *lecture*) |
|---|---|---|---|
| Ses dossiers / tous les dossiers | Les siens | Tous | Tous |
| Rapport Word | Oui (lien 7 j) | Oui | Oui |
| Rapport Markdown, export CSV | Non | Oui | Non |
| Renvoyer l'e-mail, relancer, marquer entretien ou rappel | Non | Oui | Non |
| Coordonnées complètes (nom, e-mail, téléphone) | Les siennes | Oui | Oui |
| Journal d'audit d'un dossier | Non | Oui | Oui |
| Demander un rappel | Oui | — | — |

---

## 7. Exemple de rapport

Un rapport est un **document Word de 4 pages** (`Diagnostic_DC-KNOWING_JPO-2026-0042.docx`), produit à partir du Markdown ci-dessous. Les exemples complets (Word, PDF et Markdown) sont dans `exemples/`. Le cas ci-dessous est le **cas type** du dépôt (`exemple_entree.json`) : un commerce de gros de 15 salariés, chiffre d'affaires de 125 M FCFA, FNE non activée, CMU en retard.

### 7.1 Comment le score de ce cas est calculé

**Performance : 50 / 100 (C)** — toutes les données sont présentes (couverture 100 %).

| Bloc | Valeur lue | Points |
|---|---|---|
| Chiffre d'affaires et croissance | +5,9 % vs N-1, CA ≥ 100 M | 14 / 20 |
| Marge brute et EBE | Marge 34,4 % · EBE 8,8 % | 11 / 20 |
| Résultat net | 1,2 % du CA | 3 / 15 |
| Trésorerie et délais | Trésorerie −1,5 M · clients 77 j · fournisseurs 34 j | 6 / 20 |
| Masse salariale / CA | 14,4 % | 10 / 10 |
| Endettement / capitaux propres | 61,9 % | 6 / 15 |

**Conformité : 75 / 100 (B)**

| Bloc | Constat | Points |
|---|---|---|
| Déclarations fiscales (DGI) | À jour | 25 / 25 |
| FNE | Non activée | 3 / 25 |
| Régime fiscal | Réel simplifié déclaré, RME attendu, mais CA ≥ 100 M : option ouverte | 25 / 25 |
| CNPS et obligations sociales | CNPS à jour (15) · ITS et DISA à jour, CMU en retard (2 sur 3 → 7) | 22 / 25 |

Chiffres déduits utiles au rapport : trésorerie nette −1,5 M · délai clients 77 j (repère 60 j) → gain de trésorerie possible ≈ 7 M FCFA · impôt minimum de 3 M (supérieur à l'IS théorique de 1,1 M).

### 7.2 Le rapport complet (cas type A) — Markdown tel que produit par le moteur

````markdown
---
entreprise: Client_A — Commerce de gros
periode: Exercice 2025 (du 01/01/2025 au 31/12/2025)
date: 16/12/2026
reference: JPO-2026-0042
---

# Le diagnostic de votre entreprise

**Client_A — Commerce de gros** · 15 salariés · Exercice 2025 · Rapport remis le 16 décembre 2026

```scores
Santé financière | 50 | C | **Fragile.** Vos ventes progressent, mais l'entreprise gagne peu et manque de trésorerie.
Conformité | 75 | B | **Correcte.** Vos déclarations sont à jour ; deux obligations restent à régulariser.
```

> [!AVIS] Notre avis en une phrase
> Votre entreprise a une activité solide qui grandit, mais elle travaille beaucoup pour un bénéfice faible et vit sur son découvert bancaire. Les problèmes ont des causes claires et se corrigent : le plan d'action de la page 4 vous montre par où commencer.

## Ce qu'il faut retenir

- **Votre activité grandit.** Vous avez vendu davantage qu'en 2024 : vos clients vous font confiance, c'est votre principal atout.
- **Votre marge est trop faible.** Une fois les marchandises, les salaires et les frais payés, il reste très peu de bénéfice. La cause principale : le prix d'achat de vos marchandises.
- **Votre trésorerie est sous tension.** Vos clients vous paient bien plus tard que vous ne payez vos fournisseurs. C'est votre banque qui comble l'écart, et cela vous coûte des agios.
- **Deux obligations sont à régulariser vite :** la facture normalisée électronique (FNE) n'est pas activée et la cotisation CMU est en retard.

## Comment lire ce rapport

Chaque note va de **A** (très bien) à **D** (situation critique). Les couleurs suivent la même logique : **vert** pour ce qui va bien, **orange** pour ce qui est à surveiller, **rouge** pour ce qui doit être corrigé. La page 2 explique votre santé financière, la page 3 votre trésorerie et vos obligations, la page 4 ce que nous vous conseillons de faire.

===PAGE===

# Votre santé financière, expliquée

Voici votre entreprise vue sous quatre angles, et ce que cela veut dire pour vous.

```indicateur
statut: vert
titre: Activité
valeur: +6 % de ventes
mot: Bon
texte: Votre chiffre d'affaires atteint **125 millions FCFA**, en hausse sur 2024 : vos clients vous restent fidèles.
conseil: profitez de cette dynamique pour revoir vos prix plutôt que d'accorder davantage de remises.
```

```indicateur
statut: rouge
titre: Rentabilité
valeur: 1 FCFA gagné sur 100 FCFA vendus
mot: À corriger
texte: C'est trop peu : viser au moins 5 FCFA est raisonnable. Les achats absorbent près des deux tiers de vos ventes et ne laissent presque rien pour couvrir le reste.
conseil: gagner 2 points sur vos prix d'achat ou de vente suffirait à doubler votre bénéfice.
```

```indicateur
statut: rouge
titre: Trésorerie
valeur: Négative
mot: À corriger
texte: Votre compte en banque est à découvert de façon durable. Ce n'est pas une perte : c'est de l'argent bloqué chez vos clients, qui tardent à payer (voir page 3).
conseil: suivez votre trésorerie chaque semaine et relancez vos clients dès le lendemain de l'échéance.
```

```indicateur
statut: orange
titre: Endettement
valeur: Raisonnable
mot: À surveiller
texte: Vos emprunts représentent près des deux tiers de vos fonds propres. C'est supportable, mais cela réduit votre marge de manœuvre si la trésorerie reste tendue.
conseil: évitez tout nouvel emprunt qui ne rapporte pas directement de l'activité.
```

```graphique repartition
titre: Pour 100 FCFA vendus, où va votre argent ?
Achats de marchandises | 65.6 | #525252
Salaires | 14.4 | #A3A3A3
Autres charges | 11.2 | #D4D4D4
Amortissements | 2.8 | #E5E5E5
Frais bancaires | 2.4 | #C9C9C9
Impôt | 2.4 | #EFEFEF
Bénéfice | 1.2 | #FFD700
```

La barre jaune, presque invisible, est votre bénéfice. Le vrai levier est la plus grande barre (achats de marchandises) : chaque point gagné dessus devient du bénéfice.

**En clair :** votre entreprise ne manque pas de clients, elle manque de marge. C'est une bonne nouvelle : la marge se travaille par la négociation et les prix, sans avoir à trouver de nouveaux marchés.

===PAGE===

# Votre trésorerie et vos obligations

## Pourquoi votre trésorerie est tendue

L'argent rentre trop tard : vos clients vous paient en **deux mois et demi**, vous payez vos fournisseurs en **un mois**. Entre les deux, c'est votre découvert bancaire qui finance vos clients.

```graphique comparaison
titre: Délais de paiement, en jours
unite: jours
Vos clients vous paient en | 77 | repère 60 j | orange
Vous payez vos fournisseurs en | 34 | repère 45 j | orange
```

> [!CONSEIL] Le bon réflexe
> Faire payer vos clients en deux mois libérerait environ **7 millions FCFA**, sans vendre un produit de plus.

## Vos obligations fiscales et sociales

| Obligation | Votre situation | Ce qu'il faut faire |
|---|---|---|
| Déclarations fiscales (DGI) | {vert} À jour | Rien à signaler. |
| Facture normalisée électronique (FNE) | {rouge} Non activée | **Urgent :** obligatoire depuis 2025 (arrêté n°0337 du 9 mai 2025). |
| Régime fiscal | {vert} Cohérent | Rien à signaler. |
| CNPS, ITS et DISA | {vert} À jour | Rien à signaler. |
| CMU | {orange} En retard | Payer l'arriéré, puis l'intégrer à la paie. |

> [!INFO] Bon à savoir
> - **Impôt minimum :** vous payez le plancher de 3 millions FCFA. Améliorer votre marge ne vous coûtera donc pas d'impôt en plus au début.
> - **Échéances :** TVA et ITS de décembre au 15 janvier 2027 ; régularisation de l'ITS au 15 février 2027.

===PAGE===

# Votre plan d'action

```action
priorite: 1
titre: Vous mettre en règle : FNE et CMU
pourquoi: ce sont les deux seuls points de non-conformité de votre dossier, et les plus risqués.
comment: inscription à la FNE auprès de la DGI ; paiement de l'arriéré CMU, puis calcul automatique sur la paie.
delai: sous 30 jours
outil: Flow Sell, Flow RH
```

```action
priorite: 2
titre: Faire payer vos clients plus vite
pourquoi: c'est la cause principale de votre découvert.
comment: relance dès le lendemain de l'échéance et acompte à la commande.
gain: environ 7 millions FCFA de trésorerie
delai: 3 à 6 mois
outil: Flow Sell
```

```action
priorite: 2
titre: Suivre votre trésorerie chaque semaine
pourquoi: anticiper les tensions au lieu de les subir.
comment: un tableau des entrées et sorties prévues sur 13 semaines.
delai: dès ce mois-ci
outil: Flow Compta
```

```action
priorite: 3
titre: Gagner 2 points de marge
pourquoi: votre bénéfice est trop faible pour financer votre croissance.
comment: renégocier vos achats, revoir prix et remises.
gain: environ 2 millions FCFA par an
delai: 6 à 12 mois
outil: Flow Sell
```

## Votre feuille de route sur 12 mois

| 0-3 mois : sécuriser | 3-6 mois : libérer du cash | 6-12 mois : rentabiliser |
|---|---|---|
| FNE et CMU en règle | Clients payés en 2 mois | +2 points de marge |
| Trésorerie suivie chaque semaine | Fournisseurs renégociés | 5 FCFA gagnés sur 100 |
| Tableau de bord mensuel | Stocks ajustés aux ventes | Croissance sans découvert |

> [!AVIS] Prochaine étape : votre entretien individuel
> Un expert DC-KNOWING chiffre ce plan avec vous et vous montre les outils Flow qui l'automatisent.
> **27 22 42 14 43 · 07 67 13 19 93 · portaildck.dc-knowing.com**

<!-- mention -->
Diagnostic établi sur vos seuls documents, calculs selon le SYSCOHADA révisé. Ce n'est ni un audit, ni une certification des comptes, ni un avis juridique.
````

### 7.3 Comment lire les balises

| Balise | Rendu dans le Word |
|---|---|
| `---` (en-tête) | Page de titre : entreprise, période, date, référence |
| ` ```scores ` | Deux grandes pastilles (note sur 100, grade A à D, phrase) |
| `> [!AVIS]`, `> [!CONSEIL]`, `> [!INFO]` | Encadrés de couleur |
| ` ```indicateur ` | Carte à feu vert, orange, rouge ou gris, avec « valeur », « mot » (Bon, À surveiller, À corriger, Non évalué), explication et conseil |
| ` ```graphique repartition ` / ` comparaison ` | Graphique en barres dessiné en SVG puis inséré en image |
| ` ```action ` | Carte d'action (priorité, pourquoi, comment, gain, délai, outil Flow) |
| `{vert}` `{orange}` `{rouge}` `{gris}` dans un tableau | Pastille de couleur devant le statut |
| `===PAGE===` | Saut de page |
| `<!-- mention -->` | Mention légale en pied de dernière page |

### 7.4 Deux autres cas fournis dans `exemples/`

| Cas | Fichier | Performance | Conformité | Ce que cela montre |
|---|---|---|---|---|
| **B — entreprise saine** | `Diagnostic_Client_B_entreprise_saine.md` | **92 / 100 (A)** | **100 / 100 (A)** | Textes positifs, aucune action de mise en règle, plan « Piloter avec un tableau de bord mensuel » |
| **C — données manquantes** | `Diagnostic_Client_C_donnees_manquantes.md` | **32 / 100 (D)** | **46 / 100 (C)** | CA N-1 absent (indicateur « Non évalué » en gris), pas de délais de paiement calculables (« Nous les mesurerons avec vous pendant l'entretien »), fonds propres négatifs, 4 obligations en défaut |

Rapport du **cas C** (extraits utiles : indicateurs gris, trésorerie sans délais, obligations nombreuses) :

````markdown
---
entreprise: Client_C — Négoce
periode: Exercice 2025 (du 01/01/2025 au 31/12/2025)
date: 16/12/2026
reference: JPO-2026-0042
---

# Le diagnostic de votre entreprise

**Client_C — Négoce** · 15 salariés · Exercice 2025 · Rapport remis le 16 décembre 2026

```scores
Santé financière | 32 | D | **Critique.** L'entreprise perd de l'argent ou n'a plus de marge de sécurité.
Conformité | 46 | C | **Insuffisante.** 4 obligations restent à régulariser.
```

> [!AVIS] Notre avis en une phrase
> Votre entreprise a une base de clients réelle, mais elle perd aujourd'hui de l'argent et vit sur son découvert bancaire. Les problèmes ont des causes claires et se corrigent : le plan d'action de la page 4 vous montre par où commencer.

## Ce qu'il faut retenir

- **Votre entreprise perd de l'argent.** Les dépenses dépassent les ventes. Le poste qui pèse le plus : le prix d'achat de vos marchandises.
- **Votre trésorerie est négative.** Votre compte est durablement à découvert.
- **Plusieurs obligations sont à régulariser vite :** les déclarations fiscales en retard, la facture normalisée électronique (FNE) n'est pas activée, les cotisations CNPS sont en retard et la cotisation CMU est en retard.

## Comment lire ce rapport

Chaque note va de **A** (très bien) à **D** (situation critique). Les couleurs suivent la même logique : **vert** pour ce qui va bien, **orange** pour ce qui est à surveiller, **rouge** pour ce qui doit être corrigé. La page 2 explique votre santé financière, la page 3 votre trésorerie et vos obligations, la page 4 ce que nous vous conseillons de faire.

===PAGE===

# Votre santé financière, expliquée

Voici votre entreprise vue sous quatre angles, et ce que cela veut dire pour vous.

```indicateur
statut: gris
titre: Activité
valeur: 125 millions FCFA
mot: Non évalué
texte: Le chiffre d'affaires de l'année précédente n'a pas été transmis : l'évolution ne peut pas être mesurée.
```

```indicateur
statut: rouge
titre: Rentabilité
valeur: 12 FCFA perdus sur 100 FCFA vendus
mot: À corriger
texte: Votre entreprise perd de l'argent : ses dépenses dépassent ce qu'elle encaisse. Il faut agir sur les charges et les prix sans attendre.
conseil: repérez dès maintenant les trois dépenses qui ont le plus augmenté et renégociez-les.
```

```indicateur
statut: rouge
titre: Trésorerie
valeur: Négative
mot: À corriger
texte: Votre compte en banque est à découvert de façon durable. Il faut en trouver la cause avant qu'elle ne pèse sur vos paiements.
conseil: suivez votre trésorerie chaque semaine et relancez vos clients dès le lendemain de l'échéance.
```

```indicateur
statut: rouge
titre: Endettement
valeur: Fonds propres négatifs
mot: À corriger
texte: Les pertes accumulées dépassent l'argent apporté par les associés : la loi impose de régulariser cette situation.
conseil: parlez-en à votre expert-comptable dès l'entretien.
```

===PAGE===

# Votre trésorerie et vos obligations

## Votre trésorerie

Les documents transmis ne permettent pas de calculer vos délais de paiement. Nous les mesurerons avec vous pendant l'entretien.

## Vos obligations fiscales et sociales

| Obligation | Votre situation | Ce qu'il faut faire |
|---|---|---|
| Déclarations fiscales (DGI) | {rouge} En retard | Déposer les déclarations manquantes au plus vite. |
| Facture normalisée électronique (FNE) | {rouge} Non activée | **Urgent :** obligatoire depuis 2025 (arrêté n°0337 du 9 mai 2025). |
| Régime fiscal | {vert} Cohérent | Rien à signaler. |
| ITS | {vert} À jour | Rien à signaler. |
| CNPS | {rouge} En retard | Payer l'arriéré : des majorations courent chaque jour. |
| CMU | {orange} En retard | Payer l'arriéré, puis l'intégrer à la paie. |
| DISA | {gris} Non communiqué | À vérifier ensemble. |

> [!INFO] Bon à savoir
> - **Impôt minimum :** vous payez le plancher de 3 millions FCFA. Améliorer votre marge ne vous coûtera donc pas d'impôt en plus au début.
> - **Échéances :** TVA et ITS de décembre au 15 janvier 2027 ; régularisation de l'ITS au 15 février 2027.

===PAGE===

# Votre plan d'action

```action
priorite: 1
titre: Vous mettre en règle : DGI, FNE, CNPS et CMU
pourquoi: ce sont les seuls points de non-conformité de votre dossier, et les plus risqués.
comment: dépôt des déclarations en retard ; inscription à la FNE auprès de la DGI ; paiement de l'arriéré CNPS ; paiement de l'arriéré CMU, puis calcul automatique sur la paie.
delai: sous 30 jours
outil: Flow Compta, Flow Sell, Flow RH
```

```action
priorite: 2
titre: Suivre votre trésorerie chaque semaine
pourquoi: anticiper les tensions au lieu de les subir.
comment: un tableau des entrées et sorties prévues sur 13 semaines.
delai: dès ce mois-ci
outil: Flow Compta
```

```action
priorite: 3
titre: Gagner 2 points de marge
pourquoi: votre bénéfice est trop faible pour financer votre croissance.
comment: renégocier vos achats, revoir prix et remises.
gain: environ 2 millions FCFA par an
delai: 6 à 12 mois
outil: Flow Sell
```

## Votre feuille de route sur 12 mois

| 0-3 mois : sécuriser | 3-6 mois : libérer du cash | 6-12 mois : rentabiliser |
|---|---|---|
| Obligations en règle | Délais clients mesurés | +2 points de marge |
| Trésorerie suivie chaque semaine | Fournisseurs renégociés | 5 FCFA gagnés sur 100 |
| Tableau de bord mensuel | Stocks ajustés aux ventes | Croissance sans découvert |

> [!AVIS] Prochaine étape : votre entretien individuel
> Un expert DC-KNOWING chiffre ce plan avec vous et vous montre les outils Flow qui l'automatisent.
> **27 22 42 14 43 · 07 67 13 19 93 · portaildck.dc-knowing.com**

<!-- mention -->
Diagnostic établi sur vos seuls documents, calculs selon le SYSCOHADA révisé. Ce n'est ni un audit, ni une certification des comptes, ni un avis juridique.
````

---

## 8. Écarts constatés et points à vérifier

Ces points viennent de la lecture du code ; aucun n'a été corrigé dans cette documentation.

| # | Constat | Pourquoi c'est important | Où |
|---|---|---|---|
| 1 | **Le site promet plus que le rapport ne contient.** L'accueil annonce « 8 indicateurs clés avec feux vert, orange, rouge » (page 1) et « jusqu'à 6 actions priorisées » (page 4). Le rapport réel contient **4 indicateurs** (page 2) et **4 actions au plus**. | Un visiteur peut s'attendre à 8 indicateurs et 6 actions. À aligner sur le rapport (ou l'inverse) avant le 16 décembre. | `index.html` (cartes « Page 1 » et « Page 4 ») ; `word/generer_rapport.py` (`actions` : « 4 actions maximum ») |
| 2 | **Double comptage possible** quand une balance et un journal des ventes couvrent la même période : le serveur additionne le même poste venu de deux fichiers (CA retenu 200 M au lieu de 100 M dans le test). | Fausse tous les scores de ce dossier. | `backend/app/comprehension.py` (`Comprehension.ajouter`) ; détail dans `docs/IA_FONCTIONNEMENT.md` § 14 |
| 3 | **Score de conformité purement déclaratif** : il suit les cases cochées par le visiteur, sans vérification sur pièces. L'IA n'intervient pas dessus. | Un visiteur qui coche « Tout est à jour » obtient au moins 22 à 25 points par bloc, même s'il est en retard. À dire en entretien. | `backend/app/pipeline.py` (`build_data`) |
| 4 | **Pas de contrôle des 4 pages en production** (LibreOffice absent sur Vercel). | La colonne « pages » reste vide ; un dossier atypique pourrait dépasser 4 pages sans alerte. | `backend/app/report.py` (`build_report`) |
| 5 | **Le moteur calcule plus que le rapport n'affiche** : `kpis()`, `plan_action()` (6 actions), `orientation()` et le calendrier fiscal existent dans `moteur_rapport.py` mais ne servent plus à la rédaction Word (ancien PDF). | Risque de confusion en modifiant le moteur : seuls `calc`, `score_performance` et `score_conformite` alimentent le rapport actuel. | `moteur_rapport.py` |
| 6 | **Maquette `rapport.html` obsolète** : elle décrit l'ancien PDF de 3 pages. | Ne représente pas le rapport livré (Word de 4 pages). | `checkup360-front/checkup360-front/rapport.html`, `README.md` |
| 7 | **Échéances fiscales écrites en dur** (« 15 janvier 2027 », « 15 février 2027 ») dans le texte du rapport. | À revoir si l'événement ou l'exercice change. | `word/generer_rapport.py` (`page3`) |
| 8 | **L'OCR des PDF numérisés n'est pas installé en production.** `pytesseract` est commenté dans `backend/requirements.txt` et le binaire Tesseract n'existe pas sur Vercel : un PDF scanné fait échouer la lecture (e-mail d'excuse, rappel d'un conseiller). Le site, lui, accepte les « PDF natifs ou numérisés ». | Un visiteur qui dépose sa DSF scannée n'obtient pas de rapport automatique. À corriger sur le site (texte) ou côté serveur avant le 16 décembre. | `backend/app/readers.py` (`_ocr_pdf`), `backend/requirements.txt` |

---

## 9. Fichiers de référence

| Sujet | Fichier |
|---|---|
| Formulaires, écrans visiteur | `checkup360-front/checkup360-front/index.html`, `assets/js/app-visiteur.js`, `assets/js/api.js` |
| Espace conseiller | `conseiller.html`, `assets/js/app-conseiller.js` |
| Validation serveur, routes | `backend/app/main.py`, `backend/app/schemas.py` |
| Pipeline | `backend/app/pipeline.py` (+ `readers.py`, `anonymize.py`, `pseudonymise.py`, `comprehension.py`, `extraction.py`, `llm.py`) |
| Scores et indicateurs | `moteur_rapport.py` |
| Rédaction du rapport | `word/generer_rapport.py`, `word/md_vers_word.js`, `word/GUIDE_MARKDOWN.txt` |
| Événement, créneaux, rappels | `backend/app/evenement.py`, `backend/app/main.py` |
| E-mails | `supabase/functions/envoyer-rapport/index.ts`, `supabase/templates/` |
| Base de données | `supabase/migrations/` |
| Exemples de rapports | `exemples/`, `exemple_entree.json` |
| Fonctionnement de l'IA | `docs/IA_FONCTIONNEMENT.md` |
| Conformité (registre, AIPD, sous-traitants) | `docs/conformite/` |
