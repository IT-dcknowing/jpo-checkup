-- Check-up 360 — mise à jour du 9 décembre 2026
-- 1. Dépôt incomplet complété par l'administrateur (statut « a_completer »)
-- 2. Saisie manuelle des chiffres (sans document)
-- 3. Enquête de satisfaction (clients actuels) et attentes (prospects), avec le cap 2027
-- À appliquer après les migrations existantes (supabase db push). Accès : serveur (service_role) uniquement,
-- comme pour les autres tables ; l'espace conseillers lit via l'API admin.

-- 1. Statut « à compléter » --------------------------------------------------------------
alter table public.rapports drop constraint if exists rapports_statut_check;
alter table public.rapports add constraint rapports_statut_check
  check (statut in ('a_completer', 'en_attente', 'genere', 'valide', 'envoye', 'erreur'));
alter table public.rapports drop constraint if exists rapports_etape_check;
alter table public.rapports add constraint rapports_etape_check
  check (etape in ('A_COMPLETER', 'EN_ATTENTE', 'LECTURE', 'MAPPING_IA', 'CALCUL', 'RAPPORT', 'TERMINE', 'VALIDE', 'ENVOYE', 'ERREUR'));

alter table public.rapports
  add column if not exists elements_manquants  jsonb not null default '[]'::jsonb,  -- liste affichée au conseiller
  add column if not exists formulaire_origine  jsonb,                               -- réponses du visiteur, jamais modifiées
  add column if not exists champs_completes    jsonb not null default '[]'::jsonb,  -- [{champ, ancienne, nouvelle, par, le}]
  add column if not exists mode_donnees        text not null default 'fichiers'
                           check (mode_donnees in ('fichiers', 'saisie', 'mixte')),
  add column if not exists saisie_manuelle     jsonb,                               -- postes N et N-1 (voir 04_moteur)
  add column if not exists valide_par          text,
  add column if not exists valide_le           timestamptz;
create index if not exists rapports_statut_idx on public.rapports (statut, jour_evenement);

-- 3. Satisfaction, attentes et cap 2027 --------------------------------------------------
create table if not exists public.satisfaction (
  id                  uuid primary key default gen_random_uuid(),
  rapport_id          uuid references public.rapports (id) on delete set null,
  user_id             uuid references auth.users (id) on delete set null,
  created_at          timestamptz not null default now(),
  jour_evenement      date,
  type_client         text not null check (type_client in ('ACTUEL', 'REACTIVER', 'PROSPECT')),
  offre_actuelle      text,
  collaborateur       text,
  -- clients actuels
  note_globale        smallint check (note_globale between 1 and 5),
  note_recommandation smallint check (note_recommandation between 0 and 10),
  points_forts        text[] not null default '{}',
  points_forts_libre  text,
  a_ameliorer         text[] not null default '{}',
  a_ameliorer_libre   text,
  attentes_2027       text check (char_length(attentes_2027) <= 300),
  accord_recontact    boolean not null default false,
  -- prospects
  attentes_cabinet    text[] not null default '{}',     -- 3 choix au plus
  comptable_actuel    text check (comptable_actuel in ('aucun', 'interne', 'autre_cabinet')),
  manque_actuel       text,
  souhaite_rdv        boolean,
  -- tous
  cap_2027_categorie  text check (cap_2027_categorie in ('vendre_plus', 'gagner_plus', 'mise_en_regle',
                        'financement', 'ouvrir_investir', 'recruter', 'organisation')),
  cap_2027_phrase     text check (char_length(cap_2027_phrase) <= 200),
  alerte_dirigeant    boolean generated always as (
                        accord_recontact and (coalesce(note_globale, 5) <= 2 or coalesce(note_recommandation, 10) <= 6)
                      ) stored
);
create index if not exists satisfaction_jour_idx on public.satisfaction (jour_evenement, type_client);
create index if not exists satisfaction_alerte_idx on public.satisfaction (alerte_dirigeant) where alerte_dirigeant;

alter table public.satisfaction enable row level security;   -- aucune politique : pas d'accès client direct
revoke all on public.satisfaction from public, anon, authenticated;
grant select, insert, update, delete on public.satisfaction to service_role;

-- Vue de synthèse pour l'onglet « Satisfaction » de l'espace conseillers
create or replace view public.satisfaction_synthese as
select jour_evenement, type_client, offre_actuelle, collaborateur,
       count(*)                                                        as reponses,
       round(avg(note_globale)::numeric, 2)                            as note_moyenne,
       round(100.0 * count(*) filter (where note_recommandation >= 9) / nullif(count(note_recommandation), 0), 1) as pct_recommandent,
       round(100.0 * count(*) filter (where note_recommandation <= 6) / nullif(count(note_recommandation), 0), 1) as pct_critiquent,
       count(*) filter (where alerte_dirigeant)                        as alertes
from public.satisfaction
group by jour_evenement, type_client, offre_actuelle, collaborateur;
revoke all on public.satisfaction_synthese from public, anon, authenticated;
grant select on public.satisfaction_synthese to service_role;
