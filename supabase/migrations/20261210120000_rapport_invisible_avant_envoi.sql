-- Rapport invisible pour le visiteur tant que le cabinet ne l'a pas validé et envoyé (dossiers « à compléter » : spec §4).
--
-- Avant : un visiteur, avec son propre jeton, pouvait lire par l'API REST de Supabase les colonnes du rapport (données, scores,
-- journal, chemins des fichiers) et télécharger le Word depuis le stockage dès sa génération, donc avant la validation du
-- conseiller. L'API du projet ne l'exposait déjà plus ; ces droits ferment le passage direct.
--
-- Les colonnes ci-dessous ne sont plus lisibles par un visiteur, que le dossier soit envoyé ou non : le site lit tout par l'API du
-- projet (clé de service), jamais directement. Colonnes qui restent lisibles : identité du dossier, statut et avancement,
-- réponses du formulaire, demandes de rappel, dates. Les colonnes ajoutées par la migration 20261209120000 (réponses
-- d'origine, saisie manuelle, éléments manquants, validation) n'ont jamais été accordées aux visiteurs.
revoke select on public.rapports from authenticated;
grant select (id, user_id, email, reference, titre, statut, etape, progression, jour_evenement, secteur, formulaire,
  erreur_publique, rappel_demande, rappel_effectue, entretien_realise, traitement_depuis, created_at, termine_le, envoye_le)
  on public.rapports to authenticated;

-- Stockage : le Word du rapport n'est lisible par son propriétaire qu'une fois le dossier envoyé ; le Markdown (version de
-- travail des conseillers) ne l'est plus du tout. Le serveur (clé de service) lit tout, comme avant.
create or replace function public.rapport_envoye_du_visiteur(p_chemin text)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.rapports r
     where r.user_id = (select auth.uid())
       and r.statut = 'envoye'
       and r.chemin_fichier = p_chemin
  );
$$;
revoke execute on function public.rapport_envoye_du_visiteur(text) from public, anon;
grant execute on function public.rapport_envoye_du_visiteur(text) to authenticated;

drop policy if exists "rapports : lecture de son dossier" on storage.objects;
drop policy if exists "rapports : lecture après envoi" on storage.objects;
create policy "rapports : lecture après envoi" on storage.objects
  for select to authenticated
  using (bucket_id = 'rapports'
         and (storage.foldername(name))[1] = (select auth.uid())::text
         and public.rapport_envoye_du_visiteur(name));
