-- JPO du 17 et 18 décembre 2026 : fiche honoraires remplie en ligne, par client du portefeuille.
-- Missions du cabinet cochées (période M/A, montant HT), applications Flow 2027 retenues et leur montant mensuel.
-- Structure validée par le serveur (backend/app/portefeuille.py, valider_honoraires). À appliquer après 20261216180000.

alter table public.portefeuille add column if not exists honoraires jsonb not null default '{}'::jsonb;

do $$ begin
  alter table public.portefeuille add constraint portefeuille_honoraires_objet check (jsonb_typeof(honoraires) = 'object');
exception when duplicate_object then null;
end $$;

notify pgrst, 'reload schema';
