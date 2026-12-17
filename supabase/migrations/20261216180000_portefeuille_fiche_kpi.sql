-- JPO du 17 et 18 décembre 2026 : portefeuille du cabinet pré-rempli, case « Venu », fiche check-up KPI courte et offre Flow.
-- Le portefeuille est importé par un conseiller (CSV) depuis l'espace conseillers : aucune donnée client dans ce dépôt public.
-- Lecture et écriture réservées au serveur (clé service_role) : aucun accès direct des visiteurs.

create table if not exists public.portefeuille (
  id                   uuid primary key default gen_random_uuid(),
  numero               integer,
  raison_sociale       text not null check (char_length(raison_sociale) between 1 and 200),
  cle                  text not null unique,                 -- nom normalisé (majuscules, sans accents ni ponctuation) : clé d'import
  telephone            text check (char_length(telephone) <= 60),
  email_contact        text check (char_length(email_contact) <= 200),
  ncc                  text check (char_length(ncc) <= 40),
  secteur              text check (char_length(secteur) <= 120),
  forme_juridique      text check (char_length(forme_juridique) <= 40),
  regime_fiscal        text check (char_length(regime_fiscal) <= 40),
  effectif             integer check (effectif between 0 and 100000),
  collaborateur        text check (char_length(collaborateur) <= 120),   -- collaborateur DC-KNOWING en charge du dossier
  notes_appel          text check (char_length(notes_appel) <= 500),
  comptes_apps         jsonb not null default '{}'::jsonb,   -- {"rhflow": "adresse du compte", ...} tel que dans le fichier de suivi
  prestations          text[] not null default '{}',         -- ce que le cabinet fait déjà pour le client
  honoraires_mensuels  bigint check (honoraires_mensuels between 0 and 100000000000),   -- FCFA HT par mois, aujourd'hui
  honoraires_2027      bigint check (honoraires_2027 between 0 and 100000000000),       -- FCFA HT par mois, mission cabinet 2027
  jour_prevu           date,
  venu                 boolean not null default false,
  venu_le              timestamptz,
  venu_par             text,
  chiffres             jsonb not null default '{}'::jsonb,   -- chiffres clés de l'exercice (voir backend/app/portefeuille.py)
  entretien            jsonb not null default '{}'::jsonb,   -- collaboration, perspectives 2027, retours du client
  offre                jsonb not null default '{}'::jsonb,   -- applications retenues avec le client
  maj_le               timestamptz not null default now(),
  maj_par              text,
  created_at           timestamptz not null default now()
);
create index if not exists portefeuille_collaborateur_idx on public.portefeuille (collaborateur);
create index if not exists portefeuille_venu_idx on public.portefeuille (venu);

alter table public.portefeuille enable row level security;   -- aucune politique : pas d'accès client direct
revoke all on public.portefeuille from public, anon, authenticated;
grant select, insert, update, delete on public.portefeuille to service_role;

-- Tarifs des applications (prix mensuels FCFA HT), saisis par le cabinet : aucune valeur par défaut n'est inventée.
create table if not exists public.offre_tarifs (
  code            text primary key check (code in ('comptaflow', 'sellflow', 'rhflow', 'legalflow', 'taskflow')),
  libelle         text not null,
  description     text not null default '',
  prix_mensuel    bigint check (prix_mensuel between 0 and 100000000000),
  maj_le          timestamptz not null default now(),
  maj_par         text
);
insert into public.offre_tarifs (code, libelle, description) values
  ('comptaflow', 'ComptaFlow', 'Comptabilité à jour envoyée automatiquement, accès direct du client à ses comptes'),
  ('sellflow',   'SellFlow',   'Ventes, achats, facturation normalisée DGI (FNE), produits les plus vendus et achetés'),
  ('rhflow',     'RH Flow',    'Paie automatique, déclarations sociales, écritures de paie envoyées dans ComptaFlow'),
  ('legalflow',  'LegalFlow',  'Vie juridique de la société : actes, assemblées, registres et échéances'),
  ('taskflow',   'TaskFlow',   'Suivi des tâches et des échéances partagé entre le client et le cabinet')
on conflict (code) do nothing;

alter table public.offre_tarifs enable row level security;
revoke all on public.offre_tarifs from public, anon, authenticated;
grant select, insert, update, delete on public.offre_tarifs to service_role;
