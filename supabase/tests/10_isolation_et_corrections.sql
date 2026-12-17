-- Tests d'isolation (MU-03 à MU-09, MU-11) et des fonctions ajoutées par les corrections de l'audit.
-- Chaque test lève une exception en cas d'échec ; le script s'arrête à la première erreur (ON_ERROR_STOP).
\set ON_ERROR_STOP on
create function pg_temp.ok(cond boolean, msg text) returns void language plpgsql as $$
begin if cond is not true then raise exception 'ÉCHEC : %', msg; end if; end $$;
-- exécute une requête qui DOIT échouer (droits insuffisants, contrainte...)
create function pg_temp.refus(q text, msg text) returns void language plpgsql as $$
begin
  begin execute q; exception when others then return; end;
  raise exception 'ÉCHEC (accepté à tort) : %', msg;
end $$;
grant execute on all functions in schema pg_temp to public;

-- ---------------------------------------------------------------- données : deux visiteurs A et B
insert into auth.users (id, email) values
  ('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci'), ('bbbbbbbb-0000-0000-0000-000000000002', 'b@exemple.ci');
set role service_role;
select pg_temp.ok((select count(*) from public.profiles) = 2, 'profils créés par le trigger');
insert into public.documents (id, user_id, nom_fichier, chemin, taille, type) values
  ('d0000000-0000-0000-0000-00000000000a', 'aaaaaaaa-0000-0000-0000-000000000001', 'a.csv', 'aaaaaaaa-0000-0000-0000-000000000001/a.csv', 10, 'text/csv'),
  ('d0000000-0000-0000-0000-00000000000b', 'bbbbbbbb-0000-0000-0000-000000000002', 'b.csv', 'bbbbbbbb-0000-0000-0000-000000000002/b.csv', 10, 'text/csv'),
  ('d0000000-0000-0000-0000-0000000000a2', 'aaaaaaaa-0000-0000-0000-000000000001', 'a2.csv', 'aaaaaaaa-0000-0000-0000-000000000001/a2.csv', 10, 'text/csv');
insert into storage.objects (bucket_id, name) values ('documents', 'aaaaaaaa-0000-0000-0000-000000000001/a.csv'),
  ('documents', 'bbbbbbbb-0000-0000-0000-000000000002/b.csv');

-- ---------------------------------------------------------------- creer_rapport (service_role)
select pg_temp.ok((select reference from public.creer_rapport('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci', '2026-12-16',
  'Commerce', '{"raison_sociale":"A"}', 'Société A', array['d0000000-0000-0000-0000-00000000000a']::uuid[],
  '{"d0000000-0000-0000-0000-00000000000a":"balance"}', 5)) = 'JPO-2026-0001', 'création atomique + référence');
select pg_temp.ok((select rapport_id is not null and categorie = 'balance' from public.documents where id = 'd0000000-0000-0000-0000-00000000000a'),
  'document rattaché avec sa catégorie');
-- MU-11 : le même document ne peut pas servir deux fois ; rien n'est créé
select pg_temp.refus($q$select public.creer_rapport('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci', '2026-12-16', 'Commerce',
  '{}', 'A', array['d0000000-0000-0000-0000-00000000000a']::uuid[], '{}', 5)$q$, 'document déjà rattaché');
-- document d'un autre compte
select pg_temp.refus($q$select public.creer_rapport('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci', '2026-12-16', 'Commerce',
  '{}', 'A', array['d0000000-0000-0000-0000-00000000000b']::uuid[], '{}', 5)$q$, 'document d''un autre visiteur');
select pg_temp.ok((select count(*) from public.rapports) = 1, 'transactions refusées annulées');
-- quota horaire
select pg_temp.refus($q$select public.creer_rapport('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci', '2026-12-16', 'Commerce',
  '{}', 'A', array['d0000000-0000-0000-0000-0000000000a2']::uuid[], '{}', 1)$q$, 'quota de dépôts');

-- ---------------------------------------------------------------- fusion JSON atomique
select public.fusionner_donnees((select id from public.rapports limit 1), '{"resume":{"v":1}}');
select public.fusionner_donnees((select id from public.rapports limit 1), '{"alertes":[1]}');
select pg_temp.ok((select donnees ? 'resume' and donnees ? 'alertes' from public.rapports limit 1), 'fusion sans perte de clé');

-- ---------------------------------------------------------------- reprise automatique : verrou avec bail et tentatives
select pg_temp.ok(public.prendre_traitement((select id from public.rapports limit 1), 330), 'première prise du verrou');
select pg_temp.ok(not public.prendre_traitement((select id from public.rapports limit 1), 330), 'verrou déjà pris');
update public.rapports set traitement_depuis = now() - interval '10 minutes';
select pg_temp.ok(public.prendre_traitement((select id from public.rapports limit 1), 330), 'reprise après expiration du bail');
select pg_temp.ok((select tentatives from public.rapports limit 1) = 2, 'deux tentatives comptées');
update public.rapports set traitement_depuis = null;

-- ---------------------------------------------------------------- dossier à compléter / validé (migrations 20261209120000 et 120100)
select public.journaliser((select id from public.rapports limit 1), 'A_COMPLETER', 10, '{"etape":"A_COMPLETER"}');
select pg_temp.ok((select etape = 'A_COMPLETER' and statut = 'a_completer' from public.rapports limit 1), 'journaliser conserve le statut a_completer');
select pg_temp.ok(not public.prendre_traitement((select id from public.rapports limit 1), 330), 'dossier à compléter jamais repris par le worker');
select public.journaliser((select id from public.rapports limit 1), 'VALIDE', 100, '{"etape":"VALIDE"}');
select pg_temp.ok((select etape = 'VALIDE' and statut = 'valide' from public.rapports limit 1), 'journaliser conserve le statut valide');
select pg_temp.ok(not public.prendre_traitement((select id from public.rapports limit 1), 330), 'dossier validé jamais repris par le worker');
select pg_temp.refus($q$update public.rapports set statut = 'perdu'$q$, 'statut hors liste');
select public.journaliser((select id from public.rapports limit 1), 'EN_ATTENTE', 5, '{"etape":"EN_ATTENTE"}');  -- « Générer le rapport »
select pg_temp.ok((select statut = 'en_attente' from public.rapports limit 1), 'relance par un conseiller : retour en attente');
select pg_temp.ok(public.prendre_traitement((select id from public.rapports limit 1), 330), 'dossier relancé de nouveau traitable');
update public.rapports set traitement_depuis = null;

-- ---------------------------------------------------------------- satisfaction : alerte au dirigeant et synthèse
insert into public.satisfaction (type_client, note_globale, note_recommandation, accord_recontact, cap_2027_categorie) values
  ('ACTUEL', 2, 9, true, 'vendre_plus'),      -- note basse + accord de recontact : alerte
  ('ACTUEL', 5, 10, true, null),
  ('ACTUEL', 1, 2, false, null),              -- note basse mais pas d'accord : pas d'alerte
  ('PROSPECT', null, null, false, 'financement');
select pg_temp.ok((select count(*) from public.satisfaction where alerte_dirigeant) = 1, 'alerte seulement si note basse ET accord de recontact');
select pg_temp.ok((select reponses = 3 and alertes = 1 and note_moyenne = 2.67 and pct_recommandent = 66.7
                     from public.satisfaction_synthese where type_client = 'ACTUEL'), 'synthèse des clients actuels');
select pg_temp.refus($q$insert into public.satisfaction (type_client, note_globale) values ('ACTUEL', 6)$q$, 'note globale hors 1-5');
select pg_temp.refus($q$insert into public.satisfaction (type_client, cap_2027_categorie) values ('PROSPECT', 'autre')$q$, 'catégorie de cap 2027 inconnue');

-- ---------------------------------------------------------------- quotas partagés
select pg_temp.ok(public.consommer_quota('t', 3, 5, 60) and public.consommer_quota('t', 2, 5, 60) and not public.consommer_quota('t', 1, 5, 60),
  'consommer_quota respecte le maximum');
reset role;

-- ---------------------------------------------------------------- visiteur A
set role authenticated;
set request.jwt.claim.sub = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.ok((select count(*) from public.rapports) = 1, 'A voit son dossier');
select pg_temp.ok((select count(*) from public.documents) = 2, 'A ne voit que ses documents');
select pg_temp.refus('select erreur from public.rapports', 'colonne erreur (détail technique) lisible par le visiteur');
select pg_temp.ok((select count(*) from (select id, reference, erreur_publique from public.rapports) x) = 1, 'colonnes publiques lisibles');
-- MU-03 / MU-04 : plus aucune insertion directe de document
select pg_temp.refus($q$insert into public.documents (user_id, nom_fichier, chemin, taille, type)
  values ('aaaaaaaa-0000-0000-0000-000000000001', 'x.csv', 'aaaaaaaa-0000-0000-0000-000000000001/x.csv', 1, 'text/csv')$q$, 'insertion directe de document');
-- dépôt direct dans Storage : interdit (jeton signé obligatoire)
select pg_temp.refus($q$insert into storage.objects (bucket_id, name) values ('documents', 'aaaaaaaa-0000-0000-0000-000000000001/z.csv')$q$,
  'dépôt direct dans Storage');
-- MU-05 : fichiers de B invisibles
select pg_temp.ok((select count(*) from storage.objects where name like 'bbbbbbbb%') = 0, 'fichiers de B invisibles');
-- MU-08 / MU-09
select pg_temp.refus($q$update public.rapports set user_id = 'bbbbbbbb-0000-0000-0000-000000000002'$q$, 'changement de propriétaire');
select pg_temp.refus($q$update public.documents set rapport_id = null$q$, 'modification d''un document');
update public.rapports set rappel_demande = true;
select pg_temp.ok((select rappel_demande from public.rapports), 'demande de rappel sur son dossier');
-- N-6 : un document rattaché ne peut plus être supprimé ; un document libre, si
delete from public.documents where id = 'd0000000-0000-0000-0000-00000000000a';
select pg_temp.ok((select count(*) from public.documents where id = 'd0000000-0000-0000-0000-00000000000a') = 1, 'document rattaché conservé');
delete from public.documents where id = 'd0000000-0000-0000-0000-0000000000a2';
select pg_temp.ok((select count(*) from public.documents where id = 'd0000000-0000-0000-0000-0000000000a2') = 0, 'document libre supprimé');
-- MU-07 et tables serveur
select pg_temp.refus($q$insert into public.entretiens (rapport_id, user_id, jour, heure)
  select id, user_id, '2026-12-16', '09:00' from public.rapports$q$, 'réservation directe d''entretien');
select pg_temp.refus('select * from public.audit_logs', 'lecture du journal d''audit');
select pg_temp.refus('select * from public.quotas', 'lecture des quotas');
select pg_temp.refus('select * from public.satisfaction', 'lecture des réponses de satisfaction par un visiteur');
select pg_temp.refus('select * from public.satisfaction_synthese', 'lecture de la synthèse de satisfaction par un visiteur');
select pg_temp.refus('select formulaire_origine from public.rapports', 'réponses d''origine (colonne serveur) lisibles par le visiteur');
select pg_temp.refus('select saisie_manuelle from public.rapports', 'saisie manuelle (colonne serveur) lisible par le visiteur');
select pg_temp.refus($q$update public.rapports set statut = 'valide'$q$, 'visiteur qui valide lui-même son dossier');
select pg_temp.refus($q$select public.creer_rapport('aaaaaaaa-0000-0000-0000-000000000001', 'a@exemple.ci', '2026-12-16', 'C', '{}', 'A',
  array[]::uuid[], '{}', 99)$q$, 'fonction serveur appelée par un visiteur');
select pg_temp.refus($q$select public.consommer_quota('x', 1, 9, 60)$q$, 'quota manipulé par un visiteur');
reset role;

-- ---------------------------------------------------------------- rapport invisible au visiteur avant l'envoi
set role service_role;
update public.rapports set statut = 'genere', score_performance = 61, journal = '[{"score":61}]',
  chemin_fichier = 'aaaaaaaa-0000-0000-0000-000000000001/r.docx', chemin_markdown = 'aaaaaaaa-0000-0000-0000-000000000001/r.md',
  donnees = '{"resume":{"v":1}}';
insert into storage.objects (bucket_id, name) values ('rapports', 'aaaaaaaa-0000-0000-0000-000000000001/r.docx'),
  ('rapports', 'aaaaaaaa-0000-0000-0000-000000000001/r.md'), ('rapports', 'bbbbbbbb-0000-0000-0000-000000000002/autre.docx');
reset role;
set role authenticated;
set request.jwt.claim.sub = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.refus('select donnees from public.rapports', 'données du rapport lisibles par le visiteur');
select pg_temp.refus('select score_performance from public.rapports', 'score lisible par le visiteur');
select pg_temp.refus('select journal from public.rapports', 'journal lisible par le visiteur');
select pg_temp.refus('select chemin_fichier from public.rapports', 'chemin du Word lisible par le visiteur');
select pg_temp.ok((select count(*) from (select id, reference, statut, etape, formulaire from public.rapports) x) = 1, 'colonnes du dossier toujours lisibles');
select pg_temp.ok((select count(*) from storage.objects where bucket_id = 'rapports') = 0, 'Word invisible avant l''envoi');
reset role;
set role service_role;
update public.rapports set statut = 'envoye';
reset role;
set role authenticated;
set request.jwt.claim.sub = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.ok((select count(*) from storage.objects where bucket_id = 'rapports' and name like '%.docx') = 1, 'Word lisible une fois envoyé, le sien seulement');
select pg_temp.ok((select count(*) from storage.objects where bucket_id = 'rapports' and name like '%.md') = 0, 'version de travail (Markdown) jamais lisible');
reset role;
set role anon;
select pg_temp.refus($q$select public.rapport_envoye_du_visiteur('x')$q$, 'fonction de contrôle appelée en anonyme');
reset role;
set role service_role;
update public.rapports set statut = 'en_attente', score_performance = null, journal = '[]', chemin_fichier = null, chemin_markdown = null,
  donnees = '{}';
delete from storage.objects where bucket_id = 'rapports';
reset role;

-- ---------------------------------------------------------------- visiteur B
set role authenticated;
set request.jwt.claim.sub = 'bbbbbbbb-0000-0000-0000-000000000002';
select pg_temp.ok((select count(*) from public.rapports) = 0, 'B ne voit pas le dossier de A');
update public.rapports set rappel_demande = false;
reset role;
select pg_temp.ok((select rappel_demande from public.rapports), 'B ne peut pas modifier le dossier de A');

-- ---------------------------------------------------------------- anonyme
set role anon;
select pg_temp.refus('select * from public.rapports', 'lecture anonyme');
reset role;

-- ---------------------------------------------------------------- changement d'adresse (R-15)
update auth.users set email = 'a.nouveau@exemple.ci' where id = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.ok((select email from public.rapports) = 'a.nouveau@exemple.ci', 'adresse du dossier mise à jour');

-- ---------------------------------------------------------------- stockage : formats réellement traités (R-25)
select pg_temp.ok((select allowed_mime_types from storage.buckets where id = 'documents') =
  array['application/pdf', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'text/csv'], 'types MIME alignés');

-- ---------------------------------------------------------------- plusieurs jours, un entretien par compte
select pg_temp.ok((select jours_visite = array[jour_evenement] from public.rapports), 'jour unique repris dans jours_visite');
select pg_temp.ok(public.reserver_entretien((select id from public.rapports), 'aaaaaaaa-0000-0000-0000-000000000001', '2026-12-17', '14:15', 1),
  'réservation d''un créneau');
select pg_temp.ok((select '2026-12-17'::date = any(jours_visite) from public.rapports), 'jour réservé ajouté à la visite');
select pg_temp.ok(public.reserver_entretien((select id from public.rapports), 'aaaaaaaa-0000-0000-0000-000000000001', '2026-12-18', '14:00', 1)
  and (select count(*) from public.entretiens) = 1, 'changement de créneau : un seul entretien');
select pg_temp.ok(not public.reserver_entretien((select id from public.rapports), 'bbbbbbbb-0000-0000-0000-000000000002', '2026-12-18', '14:00', 1),
  'créneau complet refusé');

-- ---------------------------------------------------------------- courriers d'honoraires (migration 20261216120000)
-- Un courrier contient les tarifs d'un client : les deux tables ne sont lisibles ni modifiables que par le serveur (service_role).
-- Données fictives uniquement (SOCIETE EXEMPLE, références 901 et suivantes, jamais celles des vrais courriers 001 à 025).
select pg_temp.ok((select relrowsecurity from pg_class where oid = 'public.chartes_catalogue'::regclass), 'RLS activée sur chartes_catalogue');
select pg_temp.ok((select relrowsecurity from pg_class where oid = 'public.chartes_honoraires'::regclass), 'RLS activée sur chartes_honoraires');
select pg_temp.ok((select count(*) from pg_policies where schemaname = 'public' and tablename in ('chartes_catalogue', 'chartes_honoraires')) = 0,
  'aucune politique sur les courriers : pas d''accès client direct');
-- droits effectifs (table ou colonne), y compris ceux hérités de PUBLIC ou des droits par défaut du simulacre
select pg_temp.ok(not (has_table_privilege('authenticated', 'public.chartes_catalogue', 'select, insert, update, delete, truncate, references, trigger')
                    or has_any_column_privilege('authenticated', 'public.chartes_catalogue', 'select, insert, update, references')),
  'visiteur connecté : aucun droit sur chartes_catalogue');
select pg_temp.ok(not (has_table_privilege('authenticated', 'public.chartes_honoraires', 'select, insert, update, delete, truncate, references, trigger')
                    or has_any_column_privilege('authenticated', 'public.chartes_honoraires', 'select, insert, update, references')),
  'visiteur connecté : aucun droit sur chartes_honoraires');
select pg_temp.ok(not (has_table_privilege('anon', 'public.chartes_catalogue', 'select, insert, update, delete, truncate, references, trigger')
                    or has_any_column_privilege('anon', 'public.chartes_catalogue', 'select, insert, update, references')),
  'anonyme : aucun droit sur chartes_catalogue');
select pg_temp.ok(not (has_table_privilege('anon', 'public.chartes_honoraires', 'select, insert, update, delete, truncate, references, trigger')
                    or has_any_column_privilege('anon', 'public.chartes_honoraires', 'select, insert, update, references')),
  'anonyme : aucun droit sur chartes_honoraires');
select pg_temp.ok(has_table_privilege('service_role', 'public.chartes_catalogue', 'select') and has_table_privilege('service_role', 'public.chartes_catalogue', 'insert')
                  and has_table_privilege('service_role', 'public.chartes_catalogue', 'update') and has_table_privilege('service_role', 'public.chartes_catalogue', 'delete'),
  'serveur : lecture et écriture du catalogue');
select pg_temp.ok(has_table_privilege('service_role', 'public.chartes_honoraires', 'select') and has_table_privilege('service_role', 'public.chartes_honoraires', 'insert')
                  and has_table_privilege('service_role', 'public.chartes_honoraires', 'update') and has_table_privilege('service_role', 'public.chartes_honoraires', 'delete'),
  'serveur : lecture et écriture des rattachements');

-- visiteur connecté : ni lecture ni écriture (un refus doit venir des droits : pas de ligne à lire, donc une lecture « vide » ferait échouer le test)
set role authenticated;
set request.jwt.claim.sub = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.refus('select * from public.chartes_catalogue', 'lecture du catalogue des courriers par un visiteur');
select pg_temp.refus('select * from public.chartes_honoraires', 'lecture du rattachement des courriers par un visiteur');
select pg_temp.refus($q$insert into public.chartes_catalogue (reference, raison_sociale, nom_normalise, coupon, nom_fichier, fichier_path)
  values ('DCK/HON-2027/n°901', 'SOCIETE EXEMPLE', 'societe exemple', '[]', 'exemple.docx', 'chartes/901-societe-exemple.docx')$q$,
  'création d''un courrier par un visiteur');
select pg_temp.refus($q$update public.chartes_catalogue set email = 'visiteur@exemple.ci'$q$, 'modification du catalogue par un visiteur');
select pg_temp.refus($q$delete from public.chartes_catalogue$q$, 'suppression d''un courrier par un visiteur');
select pg_temp.refus($q$insert into public.chartes_honoraires (rapport_id, statut, methode) select id, 'CONFIRMEE', 'EMAIL' from public.rapports$q$,
  'visiteur qui se rattache lui-même un courrier');
select pg_temp.refus($q$update public.chartes_honoraires set statut = 'CONFIRMEE', reponse = 'accepte'$q$, 'visiteur qui confirme ou répond directement en base');
select pg_temp.refus($q$delete from public.chartes_honoraires$q$, 'suppression d''un rattachement par un visiteur');
reset role;

-- anonyme : idem
set role anon;
select pg_temp.refus('select * from public.chartes_catalogue', 'lecture du catalogue des courriers en anonyme');
select pg_temp.refus('select * from public.chartes_honoraires', 'lecture du rattachement des courriers en anonyme');
select pg_temp.refus($q$insert into public.chartes_catalogue (reference, raison_sociale, nom_normalise, coupon, nom_fichier, fichier_path)
  values ('DCK/HON-2027/n°902', 'SOCIETE EXEMPLE', 'societe exemple', '[]', 'exemple.docx', 'chartes/902-societe-exemple.docx')$q$,
  'création d''un courrier en anonyme');
select pg_temp.refus($q$update public.chartes_catalogue set email = 'anonyme@exemple.ci'$q$, 'modification du catalogue en anonyme');
select pg_temp.refus($q$delete from public.chartes_catalogue$q$, 'suppression d''un courrier en anonyme');
select pg_temp.refus($q$insert into public.chartes_honoraires (statut, methode) values ('CONFIRMEE', 'EMAIL')$q$, 'rattachement créé en anonyme');
select pg_temp.refus($q$update public.chartes_honoraires set reponse = 'accepte'$q$, 'réponse écrite en anonyme');
select pg_temp.refus($q$delete from public.chartes_honoraires$q$, 'suppression d''un rattachement en anonyme');
reset role;

-- serveur : lit et écrit
set role service_role;
insert into public.chartes_catalogue (id, reference, numero, raison_sociale, nom_normalise, type_courrier, socle, coupon, nom_fichier, fichier_path, email)
  values ('c0000000-0000-0000-0000-000000000901', 'DCK/HON-2027/n°901', 901, 'SOCIETE EXEMPLE', 'societe exemple', 'MAINTIEN', 'NON_PRECISE',
          '[{"code":"accepte","libelle":"J''accepte la proposition d''honoraires ci-dessus"}]', 'exemple-901.docx', 'chartes/901-societe-exemple.docx',
          'contact@exemple.ci');
select pg_temp.ok((select count(*) from public.chartes_catalogue) = 1, 'le serveur lit le catalogue');
update public.chartes_catalogue set ncc = '0000901A' where reference = 'DCK/HON-2027/n°901';
select pg_temp.ok((select ncc from public.chartes_catalogue where reference = 'DCK/HON-2027/n°901') = '0000901A', 'le serveur modifie le catalogue');
select pg_temp.refus($q$insert into public.chartes_catalogue (reference, raison_sociale, nom_normalise, coupon, nom_fichier, fichier_path)
  values ('DCK/HON-2027/n°901', 'AUTRE SOCIETE EXEMPLE', 'autre societe exemple', '[]', 'exemple-bis.docx', 'chartes/901-bis.docx')$q$,
  'deux courriers pour la même référence');
insert into public.chartes_honoraires (id, rapport_id, catalogue_id, reference, raison_sociale, statut, methode, score, confirme_par, confirme_le)
  select 'e0000000-0000-0000-0000-000000000901', id, 'c0000000-0000-0000-0000-000000000901', 'DCK/HON-2027/n°901', 'SOCIETE EXEMPLE',
         'CONFIRMEE', 'EMAIL', 1.0, 'test', now()
    from public.rapports limit 1;
select pg_temp.ok((select count(*) from public.chartes_honoraires where statut = 'CONFIRMEE' and rapport_id is not null) = 1, 'le serveur lit et crée un rattachement');
update public.chartes_honoraires set reponse = 'accepte', reponse_libelle = 'J''accepte la proposition d''honoraires ci-dessus', reponse_le = now();
select pg_temp.ok((select reponse = 'accepte' from public.chartes_honoraires), 'le serveur enregistre la réponse du coupon');
-- un seul rattachement par dossier (rapport_id unique)
do $$ begin
  insert into public.chartes_honoraires (rapport_id, statut, methode) select id, 'SUGGEREE', 'NOM' from public.rapports;
  raise exception 'ÉCHEC (accepté à tort) : deux rattachements pour le même dossier';
exception when unique_violation then null;
end $$;
reset role;

-- stockage : les courriers (préfixe « chartes/ », sans identifiant de visiteur) ne sont jamais lisibles ni supprimables par un visiteur,
-- même propriétaire d'un dossier envoyé
set role service_role;
insert into storage.objects (bucket_id, name) values ('rapports', 'chartes/901-societe-exemple.docx');
update public.rapports set statut = 'envoye', chemin_fichier = 'chartes/901-societe-exemple.docx';
reset role;
set role authenticated;
set request.jwt.claim.sub = 'aaaaaaaa-0000-0000-0000-000000000001';
select pg_temp.ok((select count(*) from storage.objects where bucket_id = 'rapports' and name like 'chartes/%') = 0, 'courrier invisible pour un visiteur, dossier envoyé');
select pg_temp.refus($q$insert into storage.objects (bucket_id, name) values ('rapports', 'chartes/902-faux.docx')$q$, 'dépôt d''un courrier par un visiteur');
delete from storage.objects where bucket_id = 'rapports' and name like 'chartes/%';
reset role;
select pg_temp.ok((select count(*) from storage.objects where bucket_id = 'rapports' and name like 'chartes/%') = 1, 'courrier non supprimable par un visiteur');
set role service_role;
delete from storage.objects where bucket_id = 'rapports';
reset role;

-- le bucket « rapports » accepte l'agenda .ics du planning (avant : seulement docx, pdf et markdown, le .ics n'était pas stocké)
select pg_temp.ok((select allowed_mime_types from storage.buckets where id = 'rapports') @> array['text/calendar'], 'bucket rapports : text/calendar accepté');
select pg_temp.ok((select allowed_mime_types from storage.buckets where id = 'rapports') @>
  array['application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/pdf', 'text/markdown'],
  'bucket rapports : docx, pdf et markdown toujours acceptés');

-- supprimer un dossier (purge à 30 jours, effacement par le visiteur) ne supprime pas le rattachement : la réponse du client survit
set role service_role;
delete from public.rapports;
select pg_temp.ok((select rapport_id is null and reponse = 'accepte' and reference = 'DCK/HON-2027/n°901' and raison_sociale = 'SOCIETE EXEMPLE' and statut = 'CONFIRMEE'
                     from public.chartes_honoraires where id = 'e0000000-0000-0000-0000-000000000901'),
  'dossier supprimé : le rattachement et la réponse sont conservés, rapport_id passe à null (pas de cascade)');
-- supprimer un courrier du catalogue conserve aussi le rattachement et ses instantanés (référence, raison sociale)
delete from public.chartes_catalogue where id = 'c0000000-0000-0000-0000-000000000901';
select pg_temp.ok((select catalogue_id is null and reference = 'DCK/HON-2027/n°901' and reponse = 'accepte'
                     from public.chartes_honoraires where id = 'e0000000-0000-0000-0000-000000000901'),
  'courrier supprimé du catalogue : le rattachement conserve sa référence et sa réponse');
delete from public.chartes_honoraires where id = 'e0000000-0000-0000-0000-000000000901';
select pg_temp.ok((select count(*) from public.chartes_honoraires) = 0, 'le serveur supprime un rattachement');
reset role;
-- ---------------------------------------------------------------- portefeuille JPO et tarifs 2027 : serveur uniquement
select pg_temp.ok((select count(*) from public.offre_tarifs where prix_mensuel is null) = 5, 'cinq applications, prix à compléter');
set role service_role;
insert into public.portefeuille (raison_sociale, cle) values ('Atelier Démo', 'ATELIERDEMO');
update public.portefeuille set venu = true, venu_le = now(), chiffres = '{"ca": 1000}' where cle = 'ATELIERDEMO';
update public.offre_tarifs set prix_mensuel = 25000 where code = 'comptaflow';
reset role;
select pg_temp.ok((select venu from public.portefeuille where cle = 'ATELIERDEMO'), 'case Venu enregistrée par le serveur');
select pg_temp.refus('insert into public.portefeuille (raison_sociale, cle) values (''Doublon'', ''ATELIERDEMO'')', 'clé d''import unique');
select pg_temp.refus('insert into public.offre_tarifs (code, libelle) values (''autre'', ''Autre'')', 'application inconnue refusée');
update public.portefeuille set honoraires = '{"missions": {"tva": {"coche": true, "periode": "M", "montant": 50000}}}' where cle = 'ATELIERDEMO';
select pg_temp.ok((select (honoraires->'missions'->'tva'->>'montant')::int = 50000 from public.portefeuille where cle = 'ATELIERDEMO'), 'fiche honoraires enregistrée');
select pg_temp.refus('update public.portefeuille set honoraires = ''[]'' where cle = ''ATELIERDEMO''', 'fiche honoraires : objet JSON obligatoire');
set role anon;
select pg_temp.refus('select * from public.portefeuille', 'portefeuille illisible en anonyme');
select pg_temp.refus('select * from public.offre_tarifs', 'tarifs illisibles en anonyme');
reset role;
set role authenticated;
select pg_temp.refus('select * from public.portefeuille', 'portefeuille illisible pour un visiteur connecté');
reset role;

-- ---------------------------------------------------------------- analyse préalable (balance, grand livre) : serveur uniquement
set role service_role;
insert into public.analyses_prealables (portefeuille_id, exercice, resultat)
  values ((select id from public.portefeuille where cle = 'ATELIERDEMO'), '2025', '{"version": 1}');
reset role;
select pg_temp.ok((select count(*) from public.analyses_prealables) = 1, 'analyse enregistrée par le serveur');
set role anon;
select pg_temp.refus('select * from public.analyses_prealables', 'analyses illisibles en anonyme');
reset role;
set role authenticated;
select pg_temp.refus('select * from public.analyses_prealables', 'analyses illisibles pour un visiteur connecté');
reset role;

-- ---------------------------------------------------------------- collaborateurs du Parcours JPO et attributions : serveur uniquement
set role service_role;
insert into public.collaborateurs_jpo (identifiant, nom, mot_de_passe) values ('awa.k', 'Awa K.', 'scrypt$sel$empreinte');
insert into public.portefeuille_attributions (portefeuille_id, collaborateur_id)
  values ((select id from public.portefeuille where cle = 'ATELIERDEMO'), (select id from public.collaborateurs_jpo where identifiant = 'awa.k'));
reset role;
select pg_temp.ok((select statut = 'a_faire' from public.portefeuille_attributions), 'entreprise attribuée, à faire');
select pg_temp.refus('insert into public.collaborateurs_jpo (identifiant, nom, mot_de_passe) values (''bob'', ''Bob'', ''motdepasse'')',
  'mot de passe en clair refusé (empreinte scrypt seulement)');
select pg_temp.refus('insert into public.collaborateurs_jpo (identifiant, nom, mot_de_passe) values (''Awa K'', ''Awa'', ''scrypt$a$b'')',
  'identifiant en minuscules sans espace');
select pg_temp.refus('insert into public.collaborateurs_jpo (identifiant, nom, mot_de_passe) values (''awa.k'', ''Awa bis'', ''scrypt$a$b'')',
  'identifiant unique');
select pg_temp.refus('update public.portefeuille_attributions set statut = ''fini''', 'statut inconnu refusé');
set role anon;
select pg_temp.refus('select * from public.collaborateurs_jpo', 'collaborateurs illisibles en anonyme');
select pg_temp.refus('select * from public.portefeuille_attributions', 'attributions illisibles en anonyme');
reset role;
set role authenticated;
select pg_temp.refus('select * from public.collaborateurs_jpo', 'collaborateurs illisibles pour un visiteur connecté');
select pg_temp.refus('select * from public.portefeuille_attributions', 'attributions illisibles pour un visiteur connecté');
reset role;
delete from public.portefeuille where cle = 'ATELIERDEMO';
select pg_temp.ok((select count(*) from public.analyses_prealables) = 0, 'analyses effacées avec la fiche du client');
select pg_temp.ok((select count(*) from public.portefeuille_attributions) = 0, 'attribution effacée avec la fiche du client');
delete from public.collaborateurs_jpo where identifiant = 'awa.k';
select pg_temp.ok((select count(*) from public.collaborateurs_jpo) = 0, 'le serveur supprime un collaborateur');

\echo 'Tous les tests SQL sont passés.'
