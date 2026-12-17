-- Analyse préalable d'un client du portefeuille, faite par le cabinet avant sa venue : balance, grand livre ou états financiers lus
-- par le serveur (backend/app/analyse_prealable.py). Seul le résultat est gardé, jamais les fichiers déposés.
-- À appliquer APRÈS 20261216180000_portefeuille_fiche_kpi.sql (clé étrangère vers public.portefeuille).
-- Lecture et écriture réservées au serveur (clé service_role) : aucun accès direct des visiteurs.

create table if not exists public.analyses_prealables (
  id               uuid primary key default gen_random_uuid(),
  portefeuille_id  uuid not null references public.portefeuille (id) on delete cascade,
  exercice         text check (char_length(exercice) <= 20),
  fichiers         jsonb not null default '[]'::jsonb,   -- [{"nom", "taille"}] : noms des fichiers lus, pour mémoire
  resultat         jsonb not null,                       -- base de l'analyse : chiffres, impôts, FNE, anomalies (version incluse)
  saisies          jsonb not null default '{}'::jsonb,   -- montants déclarés relevés sur les portails, CA en FNE, suivi des étapes
  cree_le          timestamptz not null default now(),
  cree_par         text,
  maj_le           timestamptz not null default now(),
  maj_par          text
);
create index if not exists analyses_prealables_client_idx on public.analyses_prealables (portefeuille_id, cree_le desc);

alter table public.analyses_prealables enable row level security;   -- aucune politique : pas d'accès client direct
revoke all on public.analyses_prealables from public, anon, authenticated;
grant select, insert, update, delete on public.analyses_prealables to service_role;
