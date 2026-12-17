# Fiche d'invitation au Check-up 360 (prospects hors cabinet)

Branche : `invitation-prospect`. À relire puis fusionner dans `main` par un collaborateur.

## Ce que fait la branche
- Ajoute une page publique imprimable : `invitation.html` (URL après déploiement : `/invitation.html`).
- Elle sert à inviter une entreprise qui n'est pas cliente du cabinet au Check-up 360.
- Contenu de la fiche (une page A4) :
  1. Entreprise invitée : numéro d'invitation, nom, interlocuteur, téléphone, e-mail, secteur (champs à remplir).
  2. 01 « Ce que vous apportez » : chiffre d'affaires, balance ou grand livre ou états financiers, export FNE, déclarations.
  3. 02 « Ce que nous analysons » : situation générale, chiffre d'affaires, charges et résultat, impôts et déclarations,
     outils de gestion, trésorerie et banque.
  4. 03 « Ce que vous emportez » : rapport 6 pages, planning 2027, plan d'action, entretien ; codes QR du portail
     du cabinet (portaildck.dc-knowing.com) et du site JPO (jpo-checkup.vercel.app).
  5. 04 « La Suite Flow » : ComptaFlow, SellFlow, RH Flow, LegalFlow, TaskFlow, Autre ; case à cocher, prix mensuel
     à saisir, total des applications cochées calculé.
  6. Rendez-vous, « Invité par », « Contact cabinet ».
- Règle métier : les prospects de l'extérieur ne prennent que les abonnements aux applications
  (pas l'honoraire de 1 % du chiffre d'affaires, réservé aux clients du cabinet).

## Fichiers (tous nouveaux, aucun fichier existant modifié)
- `checkup360-front/checkup360-front/invitation.html`
- `checkup360-front/checkup360-front/assets/css/invitation.css` (écran + impression A4)
- `checkup360-front/checkup360-front/assets/js/invitation.js` (lignes des applications, total, boutons Imprimer et Vider)
- `docs/INVITATION_PROSPECT.md` (ce fichier)
- Réutilise `assets/img/qr-portail-dck.svg` et `assets/img/qr-jpo-checkup.svg` déjà présents sur `main`.

## Ce qu'elle ne fait pas
- Rien n'est envoyé ni enregistré : page statique, pas d'appel à l'API, pas de base de données, pas de migration.
- Les prix 2027 des applications ne sont pas fixés : ils se saisissent à la main sur la page (ou s'écrivent au stylo).
  Quand ils seront décidés, on pourra les pré-remplir dans `APPS` de `invitation.js`.
- Pas de lien vers la page depuis les autres pages (pour ne toucher à aucun fichier existant).

## Vérifier avant de fusionner
1. `node --check checkup360-front/checkup360-front/assets/js/invitation.js`
2. Ouvrir `/invitation.html` sur l'aperçu Vercel de la branche, remplir un nom, cocher deux applications avec un prix,
   vérifier le total, puis Imprimer (A4, une page, la barre noire du haut ne doit pas s'imprimer).
3. CSP du site : aucun script en ligne, le JS est dans un fichier, conforme à `script-src 'self'`.

## Version PDF
Un PDF de la même fiche (hors Git) est produit par un générateur à part, dans le dossier du projet
`jpo/invitation-prospect/` : `fiche-invitation-prospect.pdf`.
