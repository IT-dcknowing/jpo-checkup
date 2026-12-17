-- Check-up 360 — mise à jour du 16 décembre 2026 : courriers d'honoraires établis pour les anciens clients.
-- 1. chartes_catalogue : un courrier Word importé par le cabinet (référence DCK/HON-2027/n°001 à 025), lu par le serveur.
-- 2. chartes_honoraires : le rattachement d'un dossier (ancien client) à son courrier, confirmé par un collaborateur, et la
--    réponse du client au coupon du courrier.
-- 3. Bucket « rapports » : le fichier agenda .ics du planning 2027 (text/calendar) est enfin accepté.
-- À appliquer AVANT le code et la fonction e-mail de cette version (voir DEPLOIEMENT.md). Accès : serveur (service_role) seulement.
-- Les courriers portent des tarifs de clients : ils sont rangés dans le bucket « rapports » sous « chartes/ », un préfixe qui
-- n'est le dossier d'aucun visiteur : la politique de lecture du stockage (dossier = identifiant du visiteur) les lui interdit.

-- 1. Courriers importés -------------------------------------------------------------------------
create table if not exists public.chartes_catalogue (
  id               uuid primary key default gen_random_uuid(),
  reference        text not null unique,                      -- DCK/HON-2027/n°010
  numero           integer,
  raison_sociale   text not null,
  nom_normalise    text not null,                             -- voir backend/app/chartes_etablies.py (normaliser_nom)
  attention        text,                                      -- null pour « la Direction »
  objet            text,
  type_courrier    text check (type_courrier in ('HAUSSE', 'MAINTIEN', 'PROPOSITION', 'FORMULES')),
  honoraire_actuel bigint,
  honoraire_2027   bigint,
  formules         jsonb,                                     -- [{"code":"A","libelle":"…","montant":100000}, …]
  date_effet       date,
  date_reponse     date,
  socle            text not null default 'NON_PRECISE' check (socle in ('OFFERT', 'INCLUS', 'NON_PRECISE')),
  coupon           jsonb not null check (jsonb_typeof(coupon) = 'array'),   -- [{"code":"accepte","libelle":"…"}, …]
  alertes          jsonb not null default '[]'::jsonb check (jsonb_typeof(alertes) = 'array'),  -- ambiguïtés détectées à l'import
  nom_fichier      text not null,
  fichier_path     text not null,                             -- bucket rapports : chartes/<numéro>-<nom>.docx
  ncc              text,                                      -- saisi par un conseiller : rattachement par NCC
  email            text,                                      -- saisi par un conseiller (minuscules) : rattachement automatique
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index if not exists chartes_catalogue_ncc_idx on public.chartes_catalogue (lower(ncc));
create index if not exists chartes_catalogue_email_idx on public.chartes_catalogue (lower(email));
create index if not exists chartes_catalogue_nom_idx on public.chartes_catalogue (nom_normalise);

-- 2. Rattachement d'un dossier à son courrier et réponse du client ------------------------------
-- rapport_id : « on delete set null », PAS de cascade. La purge à 30 jours supprime les dossiers vers le 15 janvier, date limite de
-- réponse des clients : leur réponse (donnée commerciale) doit survivre. reference et raison_sociale sont des instantanés.
create table if not exists public.chartes_honoraires (
  id               uuid primary key default gen_random_uuid(),
  rapport_id       uuid unique references public.rapports (id) on delete set null,
  catalogue_id     uuid references public.chartes_catalogue (id) on delete set null,
  reference        text,
  raison_sociale   text,
  statut           text not null check (statut in ('SUGGEREE', 'CONFIRMEE', 'AUCUNE')),
  methode          text check (methode in ('EMAIL', 'NCC', 'NOM', 'MANUEL')),
  score            numeric check (score between 0 and 1),
  candidats        jsonb not null default '[]'::jsonb check (jsonb_typeof(candidats) = 'array'),  -- 3 au plus
  confirme_par     text,
  confirme_le      timestamptz,
  reponse          text,                                      -- un code du coupon du courrier
  reponse_libelle  text,
  reponse_le       timestamptz,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint chartes_honoraires_reponse_confirmee check (reponse is null or statut = 'CONFIRMEE')
);
create index if not exists chartes_honoraires_catalogue_idx on public.chartes_honoraires (catalogue_id);

-- Accès : aucun pour les visiteurs (le site passe par l'API du projet, clé de service), comme les autres tables du serveur.
alter table public.chartes_catalogue enable row level security;
alter table public.chartes_honoraires enable row level security;
revoke all on public.chartes_catalogue, public.chartes_honoraires from public, anon, authenticated;
grant select, insert, update, delete on public.chartes_catalogue, public.chartes_honoraires to service_role;

-- 3. Stockage : le fichier agenda du planning 2027 -----------------------------------------------
-- Jusqu'ici le bucket refusait « text/calendar » : le .ics du planning n'était pas stocké (erreur avalée par le serveur).
update storage.buckets
   set allowed_mime_types = array[
     'application/vnd.openxmlformats-officedocument.wordprocessingml.document',  -- .docx (rapport, planning, courriers)
     'application/pdf',
     'text/markdown',
     'text/calendar'                                                             -- .ics (agenda du planning 2027)
   ]
 where id = 'rapports';
