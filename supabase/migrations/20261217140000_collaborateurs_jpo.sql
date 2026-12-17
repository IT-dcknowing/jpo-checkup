-- Parcours JPO (nouvelle logique) : collaborateurs du cabinet qui font les check-ups, et entreprises du portefeuille
-- attribuées à chacun. Créés par le super admin depuis collaborateurs.html ; chaque collaborateur se connecte sur
-- espace-collaborateur.html et ne voit que les entreprises qui lui sont attribuées.
-- À appliquer APRÈS 20261217120000_analyses_prealables.sql (clé étrangère vers public.portefeuille). Peut être rejouée.
-- Lecture et écriture réservées au serveur (clé service_role) : aucun accès direct des visiteurs.
-- Aucun mot de passe en clair : seule l'empreinte scrypt calculée par le serveur (backend/app/security.py) est gardée.

create table if not exists public.collaborateurs_jpo (
  id                uuid primary key default gen_random_uuid(),
  identifiant       text not null unique check (identifiant ~ '^[a-z0-9][a-z0-9._@+-]{2,119}$'),   -- en minuscules
  nom               text not null check (char_length(nom) between 1 and 120),
  noms_portefeuille text[] not null default '{}',   -- façon dont son nom est écrit dans la colonne « collaborateur » du portefeuille
  mot_de_passe      text not null check (mot_de_passe like 'scrypt$%'),   -- empreinte scrypt, jamais le mot de passe
  actif             boolean not null default true,
  jeton_version     integer not null default 1,     -- +1 à chaque nouveau mot de passe ou désactivation : déconnecte les sessions
  derniere_connexion timestamptz,
  cree_le           timestamptz not null default now(),
  cree_par          text,
  maj_le            timestamptz not null default now(),
  maj_par           text
);

alter table public.collaborateurs_jpo enable row level security;   -- aucune politique : pas d'accès client direct
revoke all on public.collaborateurs_jpo from public, anon, authenticated;
grant select, insert, update, delete on public.collaborateurs_jpo to service_role;

-- Une entreprise est attribuée à un seul collaborateur à la fois ; supprimer le collaborateur la rend libre.
create table if not exists public.portefeuille_attributions (
  portefeuille_id   uuid primary key references public.portefeuille (id) on delete cascade,
  collaborateur_id  uuid not null references public.collaborateurs_jpo (id) on delete cascade,
  statut            text not null default 'a_faire' check (statut in ('a_faire', 'en_cours', 'termine')),
  attribue_le       timestamptz not null default now(),
  attribue_par      text,   -- super admin, ou le collaborateur lui-même quand il prend une entreprise libre
  commence_le       timestamptz,
  termine_le        timestamptz,
  maj_le            timestamptz not null default now()
);
create index if not exists portefeuille_attributions_collab_idx on public.portefeuille_attributions (collaborateur_id, statut);

alter table public.portefeuille_attributions enable row level security;
revoke all on public.portefeuille_attributions from public, anon, authenticated;
grant select, insert, update, delete on public.portefeuille_attributions to service_role;
