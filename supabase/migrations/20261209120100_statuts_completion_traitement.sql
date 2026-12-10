-- Suite de 20261209120000 : les nouveaux statuts « a_completer » / « valide » (étapes A_COMPLETER / VALIDE) ne doivent ni être
-- repris automatiquement, ni être écrasés. Ces deux états attendent un conseiller ; aucun traitement ne doit s'y rattacher.
--  - journaliser : conserve le statut global correspondant (avant : tout état inconnu repassait à « en_attente »)
--  - prendre_traitement et index des dossiers en cours : excluent ces deux étapes (sinon le worker les relancerait)

create or replace function public.journaliser(p_id uuid, p_etape text, p_progression integer, p_evenement jsonb)
returns void
language plpgsql
security invoker
set search_path = ''
as $$
begin
  update public.rapports
     set etape = p_etape,
         progression = greatest(0, least(100, p_progression)),
         statut = case p_etape when 'ERREUR' then 'erreur' when 'ENVOYE' then 'envoye' when 'TERMINE' then 'genere'
                               when 'A_COMPLETER' then 'a_completer' when 'VALIDE' then 'valide' else 'en_attente' end,
         journal = journal || jsonb_build_array(p_evenement)
   where id = p_id;
end;
$$;

create or replace function public.prendre_traitement(p_id uuid, p_bail_secondes integer default 330)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_ok boolean;
begin
  update public.rapports
     set traitement_depuis = now(),
         tentatives = tentatives + 1
   where id = p_id
     and etape not in ('TERMINE', 'ENVOYE', 'ERREUR', 'A_COMPLETER', 'VALIDE')
     and (traitement_depuis is null or traitement_depuis < now() - make_interval(secs => p_bail_secondes))
  returning true into v_ok;
  return coalesce(v_ok, false);
end;
$$;

-- create or replace conserve les droits, mais on les réaffirme : ces fonctions ne servent qu'au serveur
revoke execute on function public.journaliser(uuid, text, integer, jsonb) from public, anon, authenticated;
revoke execute on function public.prendre_traitement(uuid, integer) from public, anon, authenticated;
grant execute on function public.journaliser(uuid, text, integer, jsonb) to service_role;
grant execute on function public.prendre_traitement(uuid, integer) to service_role;

drop index if exists public.rapports_en_cours_idx;
create index if not exists rapports_en_cours_idx on public.rapports (created_at)
  where etape not in ('TERMINE', 'ENVOYE', 'ERREUR', 'A_COMPLETER', 'VALIDE');
