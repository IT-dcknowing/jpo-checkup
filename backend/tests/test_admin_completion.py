"""Espace conseillers : compléter un dossier déposé incomplet, le générer, valider son envoi ; onglet Satisfaction.
Un dossier passé par « à compléter » ou généré par un conseiller n'est JAMAIS envoyé sans la validation d'un conseiller."""
import copy
import csv
import io
from datetime import datetime, timedelta

import pytest
from app import completion, satisfaction
from app.db import a_valider
from app.depot import ELEMENT_DONNEES
from app.llm import LLMError
from app.main import csv_sur
from app.supa import SupabaseError
from conftest import FORM
from test_api import ADMIN, CSV, SANS_CHIFFRES, admin_headers, auth, client, deposer_fichier, tok, traiter  # noqa: F401 (fixtures)
from test_formulaire_360 import ATTENTES, AVIS, NOUVEAUX, SAISIE, post

CONSEILLER = ADMIN["email"]
SAISIE_PETITE = {"N": {"CA": 80_000_000, "ACH": 50_000_000}}


# ------------------------------------------------------------------ aides
def dossier(client, tok, **over):
    """Dépôt sans fichier ni chiffre (sauf `over`) : identifiant du dossier."""
    r = post(client, tok, **over)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def ligne(client, job):
    return next(r for r in client.sb.tables["rapports"] if r["id"] == job)


def url(job, suite=""):
    return f"/api/admin/diagnostics/{job}{suite}"


def detail(client, h, job):
    r = client.get(url(job), headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def corriger(client, h, job, reponses=None, saisie=None):
    corps = {k: v for k, v in (("reponses", reponses), ("saisie_manuelle", saisie)) if v is not None}
    return client.patch(url(job, "/reponses"), json=corps, headers=h)


def generer(client, h, job):
    return client.post(url(job, "/generer"), headers=h)


def televerser(client, h, job, *fichiers):
    return client.post(url(job, "/documents"), files=[("fichiers", f) for f in fichiers], headers=h)


def rapports_envoyes(client):
    """Appels de l'Edge Function qui envoient le rapport (les e-mails d'excuse n'en sont pas)."""
    return [i for i in client.sb.invocations if i[1].get("type") in (None, "rapport")]


def actions(client, job=None):
    return [a["action"] for a in client.sb.tables["audit_logs"] if job is None or a["rapport_id"] == job]


@pytest.fixture
def h(client):
    return admin_headers(client)


@pytest.fixture
def a_valider_job(client, tok, h):
    """Dossier déposé sans rien, complété par une saisie de chiffres, généré : en attente de validation."""
    job = dossier(client, tok)
    assert corriger(client, h, job, saisie=SAISIE).status_code == 200
    assert generer(client, h, job).status_code == 200
    return job


# ------------------------------------------------------------------ le flux : à compléter -> généré -> validé -> envoyé
def test_flux_complet_jusqu_a_la_validation(client, tok, h):
    job = dossier(client, tok)
    assert ligne(client, job)["donnees"]["validation_requise"] is True  # marqueur posé dès le dépôt incomplet
    d = detail(client, h, job)
    assert d["statut"] == "A_COMPLETER" and d["a_valider"] is False and d["elements_manquants"] == [ELEMENT_DONNEES]
    assert d["documents"] == [] and d["champs_completes"] == [] and d["valide_par"] is None and d["satisfaction"] is None

    assert generer(client, h, job).status_code == 409  # rien à analyser
    assert corriger(client, h, job, saisie=SAISIE).status_code == 200
    r = generer(client, h, job)
    assert r.status_code == 200, r.text
    vue = r.json()
    assert vue["statut"] == "A_VALIDER" and vue["a_valider"] is True and vue["score_performance"] is not None
    assert vue["elements_manquants"] == [] and vue["valide_par"] is None
    row = ligne(client, job)
    assert row["etape"] == "TERMINE" and row["statut"] == "genere" and not row["envoye_le"]
    assert rapports_envoyes(client) == [] and client.llm.prompts == []  # aucun e-mail, aucune IA (chiffres saisis)

    r = client.post(url(job, "/valider-envoi"), headers=h)
    assert r.status_code == 200, r.text
    vue = r.json()
    assert vue["statut"] == "ENVOYE" and vue["a_valider"] is False and vue["valide_par"] == CONSEILLER and vue["valide_le"]
    assert rapports_envoyes(client) == [("envoyer-rapport", {"rapport_id": job}, None)]
    row = ligne(client, job)
    assert row["etape"] == "ENVOYE" and row["statut"] == "envoye" and row["envoye_le"] and row["valide_par"] == CONSEILLER
    assert row["journal"][-1]["message"] == f"Rapport validé et envoyé par {CONSEILLER}" and row["journal"][-1]["etape"] == "ENVOYE"
    assert {"generation", "validation_envoi"} <= set(actions(client, job))
    assert client.post(url(job, "/valider-envoi"), headers=h).status_code == 409  # déjà envoyé


def test_dossier_depose_complet_garde_l_envoi_automatique(client, tok, h):
    job = post(client, tok, saisie_manuelle=SAISIE).json()["job_id"]
    assert "validation_requise" not in ligne(client, job)["donnees"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE" and len(rapports_envoyes(client)) == 1
    d = detail(client, h, job)
    assert d["statut"] == "ENVOYE" and d["a_valider"] is False
    assert client.post(url(job, "/valider-envoi"), headers=h).status_code == 409


def test_le_visiteur_ne_recoit_jamais_un_rapport_partiel(client, tok, a_valider_job):
    job = a_valider_job
    mes = client.get("/api/me/diagnostics", headers=auth(tok)).json()
    assert [m["statut"] for m in mes] == ["PDF"]  # « en cours » : jamais « envoyé »
    assert mes[0]["rapport_disponible"] is False and "score_performance" not in mes[0] and "plan_action" not in mes[0]
    resume = client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()
    assert resume["statut"] == "PDF" and "verdict" not in resume and resume["rapport_disponible"] is False
    assert client.get(f"/api/diagnostics/{job}/pdf", headers=auth(tok)).status_code == 404
    jr = client.get(f"/api/diagnostics/{job}/journal", headers=auth(tok)).json()
    assert jr["statut"] == "PDF" and jr["termine"] is True and jr["reprendre"] is False
    assert not any(w in e["message"] for e in jr["evenements"] for w in ("Performance", "Conformité", "/100"))
    assert {e["etape"] for e in jr["evenements"]} <= {"A_COMPLETER", "EN_ATTENTE", "LECTURE", "CALCUL", "PDF", "INTERPRETATION"}
    assert client.post(f"/api/diagnostics/{job}/entretien", json={"jour": "2026-12-16", "heure": "09:00"}, headers=auth(tok)).status_code == 409
    assert client.post(f"/api/diagnostics/{job}/traiter", headers=auth(tok)).json() == {"etat": "termine"}
    assert client.post("/api/worker", headers=auth("secret-cron-test")).json() == {"traite": None, "interrompus": 0}
    # une fois validé, le visiteur voit le rapport
    assert client.post(url(job, "/valider-envoi"), headers=admin_headers(client)).status_code == 200
    resume = client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()
    assert resume["statut"] == "ENVOYE" and resume["rapport_disponible"] and resume["score_performance"] is not None
    assert client.get(f"/api/diagnostics/{job}/pdf", headers=auth(tok)).status_code == 200


def test_liste_filtre_a_valider_et_a_completer(client, tok, h):
    vide = dossier(client, tok)
    pret = dossier(client, client.sb.add_user("autre@exemple.ci"), saisie_manuelle=SAISIE)  # déposé complet : traitement automatique
    liste = lambda s: {d["job_id"] for d in client.get(f"/api/admin/diagnostics?statut={s}", headers=h).json()}
    assert liste("A_COMPLETER") == {vide} and liste("A_VALIDER") == set()
    assert corriger(client, h, vide, saisie=SAISIE).status_code == 200
    assert generer(client, h, vide).status_code == 200
    tous = {d["job_id"]: d for d in client.get("/api/admin/diagnostics", headers=h).json()}
    assert liste("A_VALIDER") == {vide} and liste("A_COMPLETER") == set()
    assert tous[vide]["a_valider"] is True and tous[vide]["statut"] == "A_VALIDER" and tous[pret]["a_valider"] is False
    assert {"elements_manquants", "mode_donnees"} <= set(tous[vide])


def test_un_rapport_genere_dont_l_email_a_echoue_n_est_pas_a_valider(client, tok, h):
    client.sb.email_fails = True
    job = post(client, tok, saisie_manuelle=SAISIE).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"  # flux automatique : TERMINE, e-mail en échec
    assert a_valider(client.app.state.db.get_job(job)) is False
    assert client.get("/api/admin/diagnostics?statut=A_VALIDER", headers=h).json() == []


def test_relancer_un_dossier_marque_ne_l_envoie_pas(client, tok, h):
    job = dossier(client, tok)
    corriger(client, h, job, saisie={"N": {"CA": -5}})
    assert detail(client, h, generer(client, h, job).json()["id"])["statut"] == "ERREUR"  # chiffres inexploitables
    assert corriger(client, h, job, saisie={"N": {"CA": 80_000_000}}).status_code == 200
    assert client.post(url(job, "/relancer"), headers=h).status_code == 200
    assert detail(client, h, job)["statut"] == "A_VALIDER" and rapports_envoyes(client) == []  # pas d'e-mail automatique


# ------------------------------------------------------------------ génération
def test_generer_refuse_sans_donnees_ou_hors_etat(client, tok, h):
    job = dossier(client, tok)
    r = generer(client, h, job)
    assert r.status_code == 409 and r.json()["detail"] == "Ajoutez des documents ou saisissez des chiffres avant de générer le rapport."
    assert ligne(client, job)["etape"] == "A_COMPLETER"  # rien n'a bougé
    envoye = post(client, client.sb.add_user("x@exemple.ci"), saisie_manuelle=SAISIE).json()["job_id"]
    assert generer(client, h, envoye).status_code == 409  # EN_ATTENTE : traitement automatique en cours ou à venir
    assert generer(client, h, "00000000-0000-0000-0000-000000000000").status_code == 404
    client.cookies.clear()  # sans le cookie de session conseiller
    assert client.post(url(job, "/generer")).status_code == 401


def test_generer_un_dossier_deja_a_valider_ou_envoye_est_refuse(client, a_valider_job, h):
    assert generer(client, h, a_valider_job).status_code == 409
    assert client.post(url(a_valider_job, "/valider-envoi"), headers=h).status_code == 200
    assert generer(client, h, a_valider_job).status_code == 409


def test_generer_refuse_si_un_traitement_est_en_cours(client, tok, h, monkeypatch):
    job = dossier(client, tok)
    corriger(client, h, job, saisie=SAISIE)
    monkeypatch.setattr(client.app.state.db, "claim", lambda *a, **k: False)
    assert generer(client, h, job).status_code == 409


def test_generer_depuis_une_erreur_efface_l_erreur(client, tok, h):
    job = dossier(client, tok, saisie_manuelle={"N": {"CA": -5}})
    client.sb.tables["rapports"][0].update(etape="ERREUR", statut="erreur", erreur="boom", erreur_publique="oups")
    assert corriger(client, h, job, saisie=SAISIE_PETITE).status_code == 200
    vue = generer(client, h, job).json()
    assert vue["statut"] == "A_VALIDER" and vue["erreur"] is None
    assert ligne(client, job)["erreur_publique"] is None


def test_generer_depuis_des_documents_ajoutes_par_le_cabinet(client, tok, h):
    job = dossier(client, tok)
    r = televerser(client, h, job, ("balance.csv", CSV, "text/csv"))
    assert r.status_code == 200, r.text
    assert generer(client, h, job).json()["statut"] == "A_VALIDER"
    assert client.llm.prompts and rapports_envoyes(client) == []
    assert len(client.sb.storage["documents"]) == 1  # fichiers bruts conservés (purge après 24 h)
    assert ligne_admin_documents(client, h, job) == ["balance.csv"]


# ------------------------------------------------------------------ corriger les réponses
def test_correction_fusionnee_validee_et_tracee(client, tok, h):
    job = dossier(client, tok, **NOUVEAUX)
    origine = copy.deepcopy(ligne(client, job)["formulaire"])
    r = corriger(client, h, job, {"obligations": {"greffe_rccm": "FAIT"}, "commune": " Plateau ", "statut_dgi": "EN_RETARD"})
    assert r.status_code == 200, r.text
    row, vue = ligne(client, job), r.json()
    assert row["formulaire"]["obligations"] == {**NOUVEAUX["obligations"], "greffe_rccm": "FAIT"}  # les autres réponses restent
    assert row["formulaire"]["commune"] == "Plateau" and row["formulaire"]["dgi"] == "EN_RETARD" and row["formulaire"]["cnps"] == "A_JOUR"
    assert row["formulaire_origine"] == origine and vue["formulaire_origine"] is not None  # jamais réécrit
    assert "contact_telephone" not in vue["formulaire"] and "contact_telephone" not in vue["formulaire_origine"]
    traces = {c["champ"]: c for c in vue["champs_completes"]}
    assert set(traces) == {"obligations.greffe_rccm", "commune", "statut_dgi"}
    assert (traces["commune"]["ancienne"], traces["commune"]["nouvelle"]) == ("Cocody", "Plateau")
    assert (traces["obligations.greffe_rccm"]["ancienne"], traces["obligations.greffe_rccm"]["nouvelle"]) == ("PAS_FAIT", "FAIT")
    assert {c["par"] for c in vue["champs_completes"]} == {CONSEILLER} and all(c["le"] for c in vue["champs_completes"])
    (audit,) = [a for a in actions(client, job) if a.startswith("completion_reponses")]
    assert all(c in audit for c in traces) and "Plateau" not in audit  # les champs, jamais les valeurs
    # même correction rejouée : rien de modifié, ni trace ni audit
    assert corriger(client, h, job, {"commune": "Plateau"}).status_code == 200
    assert len(ligne(client, job)["champs_completes"]) == 3 and len([a for a in actions(client, job) if a.startswith("completion_")]) == 1
    # et une deuxième correction s'ajoute à la suite
    assert len(corriger(client, h, job, {"commune": "Marcory"}).json()["champs_completes"]) == 4


def test_correction_vide_ou_sans_changement_est_sans_effet(client, tok, h):
    job = dossier(client, tok)
    assert corriger(client, h, job, {}).status_code == 200
    assert client.patch(url(job, "/reponses"), json={}, headers=h).status_code == 200
    assert not ligne(client, job).get("champs_completes") and not any(a.startswith("completion_") for a in actions(client, job))


def test_correction_efface_une_reponse_et_un_bloc(client, tok, h):
    job = dossier(client, tok, **NOUVEAUX)
    vue = corriger(client, h, job, {"cap_2027": None, "obligations": {"it_contrats": ""}, "commune": ""}).json()
    row = ligne(client, job)["formulaire"]
    assert row["cap_2027"] is None and "it_contrats" not in row["obligations"] and row["commune"] is None
    assert {c["champ"] for c in vue["champs_completes"]} == {"cap_2027.categorie", "cap_2027.phrase", "obligations.it_contrats", "commune"}


def test_correction_identite_met_a_jour_les_colonnes_du_dossier(client, tok, h):
    job = dossier(client, tok)
    vue = corriger(client, h, job, {"raison_sociale": "Nouvelle Société", "secteur": "Hôtellerie et restauration", "effectif": "40"}).json()
    row = ligne(client, job)
    assert vue["nom_reel"] == "Nouvelle Société" and vue["effectif"] == 40 and row["titre"].endswith("— Nouvelle Société")
    assert row["secteur"] == row["formulaire"]["secteur"] != FORM["secteur"]


def test_tva_corrigee_a_la_racine_et_dans_activite(client, tok, h):
    job = dossier(client, tok)
    vue = corriger(client, h, job, {"tva_exoneree": True}).json()
    form = ligne(client, job)["formulaire"]
    assert form["tva_exoneree"] is True and form["activite"]["tva_exoneree"] is True
    assert [c["champ"] for c in vue["champs_completes"]] == ["tva_exoneree"]
    corriger(client, h, job, {"activite": {"tva_exoneree": False, "detail": True}})
    form = ligne(client, job)["formulaire"]
    assert form["tva_exoneree"] is False and form["activite"]["detail"] is True and form["activite"]["tva_exoneree"] is False


@pytest.mark.parametrize("corps, champ", [
    ({"reponses": {"obligations": {"it_contrats": "PEUT_ETRE"}}}, "obligations"),
    ({"reponses": {"obligations": {"it_inconnue": "FAIT"}}}, "obligations"),
    ({"reponses": {"raison_sociale": ""}}, "raison_sociale"),
    ({"reponses": {"secteur": "Inconnu"}}, "secteur"),
    ({"reponses": {"financement": {"montant": -5}}}, "financement"),
    ({"reponses": {"type_client": "PROSPECT"}}, "type_client"),          # non modifiable
    ({"reponses": {"contact_email": "x@y.ci"}}, "contact_email"),        # non modifiable
    ({"reponses": {"jours_visite": ["2026-12-17"]}}, "jours_visite"),    # non modifiable
    ({"reponses": ["commune"]}, "reponses"),
    ({"saisie_manuelle": {"N": {"XXX": 1}}}, "saisie_manuelle"),
    ({"saisie_manuelle": {"N2": {"CA": 1}}}, "saisie_manuelle.N2"),
    ({"saisie_manuelle": "texte"}, "saisie_manuelle"),
    ({"saisie_manuelle": {"N": {"CA": 10 ** 15}}}, "saisie_manuelle"),
])
def test_correction_invalide_refusee_avec_le_champ_fautif(client, tok, h, corps, champ):
    job = dossier(client, tok)
    avant = copy.deepcopy(ligne(client, job))
    r = client.patch(url(job, "/reponses"), json=corps, headers=h)
    assert r.status_code == 422 and any(e["champ"].startswith(champ) for e in r.json()["detail"]), r.text
    assert ligne(client, job) == avant  # rien d'écrit


def test_erreurs_de_formulaire_et_de_saisie_ensemble(client, tok, h):
    job = dossier(client, tok)
    r = corriger(client, h, job, {"secteur": "Inconnu"}, {"N": {"XXX": 1}})
    assert {e["champ"].split(".")[0] for e in r.json()["detail"]} == {"secteur", "saisie_manuelle"}


def test_saisie_corrigee_poste_par_poste(client, tok, h):
    job = dossier(client, tok)
    vue = corriger(client, h, job, saisie={"N": {"CA": "80 000 000"}}).json()
    assert ligne(client, job)["saisie_manuelle"]["N"] == {"CA": 80_000_000.0} and vue["mode_donnees"] == "saisie"
    assert vue["elements_manquants"] == [] and {c["champ"] for c in vue["champs_completes"]} == {"saisie_manuelle.N.CA"}
    vue = corriger(client, h, job, saisie={"N": {"ACH": 50_000_000}, "N1": {"CA": 70_000_000}}).json()
    assert ligne(client, job)["saisie_manuelle"] == {"N": {"CA": 80_000_000.0, "ACH": 50_000_000.0}, "N1": {"CA": 70_000_000.0}}
    assert {c["champ"] for c in vue["champs_completes"]} == {"saisie_manuelle.N.CA", "saisie_manuelle.N.ACH", "saisie_manuelle.N1.CA"}
    corriger(client, h, job, saisie={"N": {"CA": None}})  # un poste vide efface
    assert ligne(client, job)["saisie_manuelle"]["N"] == {"ACH": 50_000_000.0}
    vue = corriger(client, h, job, saisie={"N": None, "N1": None}).json()  # tout effacer : le dossier manque de nouveau de données
    row = ligne(client, job)
    assert row["saisie_manuelle"] is None and row["mode_donnees"] == "fichiers" and vue["elements_manquants"] == [ELEMENT_DONNEES]
    assert vue["champs_completes"][-1]["nouvelle"] is None


def test_saisie_ajoutee_a_des_documents_donne_le_mode_mixte(client, tok, h):
    job = dossier(client, tok)
    televerser(client, h, job, ("balance.csv", CSV, "text/csv"))
    vue = corriger(client, h, job, saisie={"N": {"CA": 111_000_000}}).json()
    assert vue["mode_donnees"] == "mixte" and vue["elements_manquants"] == []


def test_correction_d_un_dossier_en_erreur(client, tok, h):
    job = dossier(client, tok, saisie_manuelle={"N": {"CA": -5}})
    assert traiter(client, tok, job)["statut"] == "ERREUR"
    vue = corriger(client, h, job, saisie={"N": {"CA": 80_000_000}}).json()
    assert vue["statut"] == "ERREUR" and vue["elements_manquants"] == []  # reste en erreur jusqu'à la génération
    assert generer(client, h, job).json()["statut"] == "A_VALIDER"


@pytest.mark.parametrize("etape", ["EN_ATTENTE", "LECTURE", "VALIDE"])
def test_correction_refusee_hors_des_etats_modifiables(client, tok, h, etape):
    job = dossier(client, tok)
    client.sb.tables["rapports"][0].update(etape=etape)
    r = corriger(client, h, job, {"commune": "Plateau"})
    assert r.status_code == 409 and "ne peut pas être modifié" in r.json()["detail"]
    assert televerser(client, h, job, ("b.csv", CSV, "text/csv")).status_code == 409


def test_droits_et_authentification_des_actions(client, tok, h, settings):
    job = dossier(client, tok, saisie_manuelle=SAISIE)
    settings.admin_accounts["lecture@dc-knowing.ci"] = {"secret": "mdp-lecture-seule", "totp": "", "role": "lecture"}
    lecture = auth(client.post("/api/admin/login", json={"email": "lecture@dc-knowing.ci", "password": "mdp-lecture-seule"}).cookies["ck_admin"])
    for r in (client.patch(url(job, "/reponses"), json={"reponses": {"commune": "X"}}, headers=lecture),
              client.post(url(job, "/documents"), files=[("fichiers", ("b.csv", CSV, "text/csv"))], headers=lecture),
              client.post(url(job, "/generer"), headers=lecture), client.post(url(job, "/valider-envoi"), headers=lecture)):
        assert r.status_code == 403
    assert client.get(url(job), headers=lecture).status_code == 200  # la lecture reste permise
    client.cookies.clear()  # le cookie de la dernière connexion ne doit pas servir d'authentification ci-dessous
    for r in (client.patch(url(job, "/reponses"), json={}), client.post(url(job, "/documents")), client.post(url(job, "/generer")),
              client.post(url(job, "/valider-envoi")), client.patch(url(job, "/reponses"), json={}, headers=auth(tok))):
        assert r.status_code == 401
    assert corriger(client, h, "00000000-0000-0000-0000-000000000000", {}).status_code == 404
    assert corriger(client, h, "pas-un-uuid", {}).status_code == 404


def test_cors_autorise_patch(client):
    origine = client.settings.cors_origins[0] if client.settings.cors_origins else "*"
    r = client.options("/api/admin/diagnostics/x/reponses", headers={"Origin": origine, "Access-Control-Request-Method": "PATCH"})
    assert r.status_code == 200 and "PATCH" in r.headers["access-control-allow-methods"]


# ------------------------------------------------------------------ rapport déjà généré, puis réponses modifiées
def test_modifier_les_reponses_d_un_rapport_a_valider_le_rend_a_regenerer(client, tok, h, a_valider_job):
    job = a_valider_job
    vue = corriger(client, h, job, {"commune": "Plateau"}).json()
    assert vue["statut"] == "A_COMPLETER" and vue["a_valider"] is False and vue["elements_manquants"] == [completion.REGENERER]
    row = ligne(client, job)
    assert row["etape"] == "A_COMPLETER" and row["statut"] == "a_completer" and row["journal"][-1]["etape"] == "A_COMPLETER"
    assert row["donnees"]["resultat_ia"]  # simple réponse du formulaire : la lecture déjà faite est conservée
    assert client.post(url(job, "/valider-envoi"), headers=h).status_code == 409  # l'ancien rapport ne part pas
    assert client.get("/api/me/diagnostics", headers=auth(tok)).json()[0]["statut"] == "A_COMPLETER"
    vue = generer(client, h, job).json()  # sans nouveau document : repart de la lecture enregistrée
    assert vue["statut"] == "A_VALIDER" and vue["elements_manquants"] == [] and client.llm.prompts == []
    assert client.post(url(job, "/valider-envoi"), headers=h).status_code == 200


def test_modifier_les_chiffres_d_un_rapport_a_valider_jette_la_lecture(client, h, a_valider_job):
    job = a_valider_job
    corriger(client, h, job, saisie={"N": {"CA": 90_000_000}})
    row = ligne(client, job)
    assert row["donnees"]["resultat_ia"] is None and row["etape"] == "A_COMPLETER"
    vue = generer(client, h, job).json()
    ca = ligne(client, job)["donnees"]["resultat_ia"]["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"]
    assert vue["statut"] == "A_VALIDER" and ca == 90_000_000.0


def test_correction_sans_changement_ne_touche_pas_un_rapport_a_valider(client, h, a_valider_job):
    assert corriger(client, h, a_valider_job, {"commune": None}).status_code == 200
    assert detail(client, h, a_valider_job)["statut"] == "A_VALIDER"


# ------------------------------------------------------------------ documents
def test_documents_ajoutes_au_dossier_du_client(client, tok, h):
    job = dossier(client, tok)
    uid = client.sb.user_id(tok)
    r = televerser(client, h, job, ("balance.csv", CSV, "text/csv"), ("Bilan 2025.pdf", b"%PDF-1.4 fake", "application/pdf"))
    assert r.status_code == 200, r.text
    vue = r.json()
    assert [(d["nom"], d["ajoute_par"], d["type"]) for d in vue["documents"]] == [("balance.csv", "cabinet", "autre"), ("Bilan 2025.pdf", "cabinet", "autre")]
    assert all(set(d) == {"id", "type", "nom", "taille", "ajoute_par", "cree_le"} for d in vue["documents"])  # ni contenu ni chemin
    assert vue["documents"][0]["taille"] == len(CSV)
    assert vue["mode_donnees"] == "fichiers" and vue["elements_manquants"] == [] and vue["statut"] == "A_COMPLETER"
    docs = client.sb.tables["documents"]
    assert len(docs) == 2 and all(d["rapport_id"] == job and d["user_id"] == uid for d in docs)
    assert all(d["chemin"].startswith(f"{uid}/cabinet-") for d in docs) and set(client.sb.storage["documents"]) == {d["chemin"] for d in docs}
    assert client.sb.storage["documents"][docs[0]["chemin"]] == CSV
    (audit,) = [a for a in actions(client, job) if a.startswith("ajout_documents")]
    assert "balance.csv" in audit and "Bilan 2025.pdf" in audit


def test_documents_du_client_et_du_cabinet_se_distinguent(client, tok, h):
    client.llm.error = LLMError("IA indisponible")
    job = dossier(client, tok, documents=[{"id": deposer_fichier(client.sb, tok, "ventes.csv", SANS_CHIFFRES), "type": "balance"}])
    assert traiter(client, tok, job)["statut"] == "ERREUR"  # lecture en échec : le fichier du client est conservé
    vue = televerser(client, h, job, ("balance.csv", CSV, "text/csv")).json()
    assert {(d["nom"], d["ajoute_par"]) for d in vue["documents"]} == {("ventes.csv", "client"), ("balance.csv", "cabinet")}
    assert vue["statut"] == "ERREUR" and vue["elements_manquants"] == []


@pytest.mark.parametrize("fichiers, statut", [
    ([], 422),
    ([("notes.txt", b"abc", "text/plain")], 422),
    ([("sans_extension", b"abc", "text/plain")], 422),
    ([("vide.csv", b"", "text/csv")], 422),
    ([("macro.pdf", b"%PDF-1.4 /JavaScript (alert)", "application/pdf")], 422),
])
def test_documents_refuses(client, tok, h, fichiers, statut):
    job = dossier(client, tok)
    r = televerser(client, h, job, *fichiers) if fichiers else client.post(url(job, "/documents"), headers=h)
    assert r.status_code == statut and client.sb.tables["documents"] == [] and client.sb.storage["documents"] == {}


def test_documents_limites_de_nombre_et_de_taille(client, tok, h):
    job = dossier(client, tok)
    s = client.settings
    trop = [(f"f{i}.csv", CSV, "text/csv") for i in range(s.max_files + 1)]
    assert televerser(client, h, job, *trop).status_code in (422, 400)
    assert televerser(client, h, job, *trop[: s.max_files]).status_code == 200  # le maximum passe
    assert televerser(client, h, job, ("de_trop.csv", CSV, "text/csv")).status_code == 422  # 10 fichiers au total par dossier
    job2 = dossier(client, client.sb.add_user("autre@exemple.ci"))
    s.max_upload_bytes = len(CSV) - 1
    assert televerser(client, h, job2, ("gros.csv", CSV, "text/csv")).status_code == 413
    s.max_upload_bytes, s.max_total_bytes = 10 * len(CSV), 3 * len(CSV)
    assert televerser(client, h, job2, *[(f"p{i}.csv", CSV, "text/csv") for i in range(4)]).status_code == 413
    s.max_total_bytes = 100
    gros = b"a;b\n" * 200_000  # 800 Ko : refusé dès la taille annoncée, avant toute lecture
    s.max_upload_bytes = len(gros) + 1
    assert televerser(client, h, job2, ("enorme.csv", gros, "text/csv")).status_code == 413


def test_documents_antivirus_refuse_le_fichier(client, tok, h, monkeypatch):
    from app import antivirus
    monkeypatch.setattr(antivirus, "clamd_scan", lambda *a, **k: "Eicar-Test")
    client.settings.clamav_host = "clamav.test"
    job = dossier(client, tok)
    r = televerser(client, h, job, ("balance.csv", CSV, "text/csv"))
    assert r.status_code == 422 and "Eicar-Test" in r.json()["detail"] and client.sb.tables["documents"] == []


def test_nom_de_fichier_assaini(client, tok, h):
    job = dossier(client, tok)
    vue = televerser(client, h, job, ("..\\..\\dossier/a\nb.csv", CSV, "text/csv")).json()
    assert "\n" not in vue["documents"][0]["nom"] and "/" not in vue["documents"][0]["nom"] and vue["documents"][0]["nom"].endswith("b.csv")


def test_documents_ajoutes_a_un_rapport_a_valider(client, h, a_valider_job):
    vue = televerser(client, h, a_valider_job, ("balance.csv", CSV, "text/csv")).json()
    row = ligne(client, a_valider_job)
    assert vue["statut"] == "A_COMPLETER" and vue["elements_manquants"] == [completion.REGENERER] and vue["mode_donnees"] == "mixte"
    assert row["donnees"]["resultat_ia"] is None
    assert generer(client, h, a_valider_job).json()["statut"] == "A_VALIDER"


def test_echec_d_enregistrement_retire_les_fichiers_deposes(client, tok, h, monkeypatch):
    job = dossier(client, tok)

    def echec(table, row):
        raise SupabaseError(500, "base indisponible")
    monkeypatch.setattr(client.sb, "insert", echec)
    r = televerser(client, h, job, ("balance.csv", CSV, "text/csv"))
    assert r.status_code == 502 and "Supabase" not in r.text
    assert client.sb.storage["documents"] == {}  # aucun fichier orphelin


# ------------------------------------------------------------------ valider et envoyer
def test_validation_refusee_hors_a_valider(client, tok, h):
    job = dossier(client, tok)
    r = client.post(url(job, "/valider-envoi"), headers=h)
    assert r.status_code == 409 and rapports_envoyes(client) == []


def test_envoi_en_echec_laisse_le_rapport_a_valider(client, h, a_valider_job):
    client.sb.email_fails = True
    r = client.post(url(a_valider_job, "/valider-envoi"), headers=h)
    assert r.status_code == 502 and "e-mail" in r.json()["detail"]
    d = detail(client, h, a_valider_job)
    assert d["statut"] == "A_VALIDER" and d["valide_par"] is None
    row = ligne(client, a_valider_job)
    assert row["etape"] == "TERMINE" and row["statut"] == "genere" and row["journal"][-1]["niveau"] == "alerte" and not row.get("valide_par")
    assert "validation_envoi_echec" in actions(client, a_valider_job) and "validation_envoi" not in actions(client, a_valider_job)
    client.sb.email_fails = False  # nouvel essai
    assert client.post(url(a_valider_job, "/valider-envoi"), headers=h).status_code == 200
    assert detail(client, h, a_valider_job)["statut"] == "ENVOYE"


def test_emails_desactives_laissent_le_rapport_a_valider(client, h, a_valider_job):
    client.settings.emails_actifs = False
    assert client.post(url(a_valider_job, "/valider-envoi"), headers=h).status_code == 502
    assert detail(client, h, a_valider_job)["statut"] == "A_VALIDER" and rapports_envoyes(client) == []


def test_deux_validations_simultanees_n_envoient_qu_un_email(client, h, a_valider_job, monkeypatch):
    monkeypatch.setattr(client.app.state.db, "prendre_validation", lambda job_id: False)  # l'autre requête a déjà pris le dossier
    assert client.post(url(a_valider_job, "/valider-envoi"), headers=h).status_code == 409
    assert rapports_envoyes(client) == []


def test_validation_sans_rapport_stocke(client, h, a_valider_job):
    ligne(client, a_valider_job)["chemin_fichier"] = None
    assert client.post(url(a_valider_job, "/valider-envoi"), headers=h).status_code == 409


def test_rapport_disparu_pendant_la_validation_revient_a_valider(client, h, a_valider_job):
    pl = client.app.state.pipeline
    ligne(client, a_valider_job)["chemin_fichier"] = None
    client.app.state.db.prendre_validation(a_valider_job)
    with pytest.raises(ValueError):
        pl.valider_envoi(a_valider_job, CONSEILLER)
    assert ligne(client, a_valider_job)["etape"] == "TERMINE"


# ------------------------------------------------------------------ onglet Satisfaction
@pytest.fixture
def reponses(client):
    """Cinq réponses (4 enquêtes, 1 attentes de prospect) et un prospect qui n'a donné que son cap 2027."""
    def depot(i, **over):
        return dossier(client, client.sb.add_user(f"visiteur{i}@exemple.ci"), jour_evenement="2026-12-16", **over)
    return {
        "alpha": depot(1, raison_sociale="Alpha SARL", type_client="ACTUEL", avis={
            "note_globale": 5, "note_recommandation": 10, "points_forts": ["accueil", "reactivite"], "a_ameliorer": ["delais"],
            "attentes_2027": "=1+1", "accord_recontact": True}),
        "beta": depot(2, raison_sociale="Beta SARL", type_client="ACTUEL", avis={
            "note_globale": 2, "note_recommandation": 4, "points_forts": ["accueil"], "a_ameliorer": ["delais", "prix"]}),
        "gamma": depot(3, raison_sociale="Gamma SARL", type_client="REACTIVER", avis={
            "note_globale": 4, "note_recommandation": 6, "accord_recontact": True}),
        "delta": depot(4, raison_sociale="Delta SARL", type_client="REACTIVER", avis={"note_globale": 3, "note_recommandation": 5}),
        "epsilon": depot(5, raison_sociale="Epsilon SARL", type_client="PROSPECT", attentes=ATTENTES),
        "zeta": depot(6, raison_sociale="Zeta SARL", type_client="PROSPECT", cap_2027={"categorie": "recruter", "phrase": "Embaucher"}),
    }


def lire(client, h, **filtres):
    r = client.get("/api/admin/satisfaction", params=filtres, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_synthese_satisfaction(client, h, reponses):
    out = lire(client, h)
    assert out["synthese"] == {
        "nb": 5, "note_moyenne": 3.5, "part_recommande": 25.0, "part_critique": 75.0,
        "points_forts": [{"code": "accueil", "n": 2}, {"code": "reactivite", "n": 1}],
        "a_ameliorer": [{"code": "delais", "n": 2}, {"code": "prix", "n": 1}], "attentes_2027": ["=1+1"],
        "attentes_prospects": [{"code": "conseil", "n": 1}, {"code": "fiscalite", "n": 1}], "rdv_demandes": 1}
    assert len(out["reponses"]) == 5  # le prospect qui n'a donné que son cap 2027 n'est pas une réponse
    par_nom = {r["entreprise"]: r for r in out["reponses"]}
    alpha = par_nom["Alpha SARL"]
    assert alpha["ref"].startswith("JPO-2026-") and alpha["type_client"] == "ACTUEL" and alpha["offre"] == "CGA" and alpha["jour"] == "2026-12-16"
    assert (alpha["note_globale"], alpha["note_recommandation"], alpha["points_forts"], alpha["accord_recontact"]) == (5, 10, ["accueil", "reactivite"], True)
    assert par_nom["Gamma SARL"]["offre"] == "CABINET" and par_nom["Epsilon SARL"]["offre"] is None and par_nom["Epsilon SARL"]["souhaite_rdv"] is True
    assert {"cree_le", "alerte", "attentes_2027", "a_ameliorer"} <= set(alpha)
    assert "consultation_satisfaction" in actions(client)


def test_alertes_de_satisfaction(client, h, reponses):
    out = lire(client, h)
    par_nom = {r["entreprise"]: r["alerte"] for r in out["reponses"]}
    # beta : note globale de 2 ; gamma : recommandation de 6 avec accord de recontact ; delta : 5 sans accord ; alpha : satisfait
    assert par_nom == {"Alpha SARL": False, "Beta SARL": True, "Gamma SARL": True, "Delta SARL": False, "Epsilon SARL": False}
    alertes = {a["entreprise"]: a for a in out["alertes"]}
    assert set(alertes) == {"Beta SARL", "Gamma SARL"}
    assert alertes["Beta SARL"]["contact"] is None  # pas d'accord de recontact : pas de coordonnées
    assert alertes["Gamma SARL"]["contact"] == {"nom": FORM["contact_nom"], "telephone": FORM["contact_telephone"], "email": "visiteur3@exemple.ci"}
    cree = datetime.fromisoformat(alertes["Gamma SARL"]["cree_le"])
    assert datetime.fromisoformat(alertes["Gamma SARL"]["rappel_avant"]) - cree == timedelta(hours=48)


def test_filtres_de_satisfaction(client, h, reponses):
    noms = lambda **f: {r["entreprise"] for r in lire(client, h, **f)["reponses"]}
    assert noms(offre="CGA") == {"Alpha SARL", "Beta SARL"} and noms(offre="CABINET") == {"Gamma SARL", "Delta SARL"}
    assert noms(type_client="PROSPECT") == {"Epsilon SARL"} and noms(type_client="REACTIVER") == {"Gamma SARL", "Delta SARL"}
    assert len(noms(jour="2026-12-16")) == 5 and noms(jour="2026-12-17") == set()
    next(r for r in client.sb.tables["satisfaction"] if r["rapport_id"] == reponses["alpha"])["collaborateur"] = "Awa Konan"
    assert noms(collaborateur="Awa Konan") == {"Alpha SARL"} and noms(collaborateur="Inconnu") == set()
    assert lire(client, h, offre="CGA", type_client="ACTUEL")["synthese"]["nb"] == 2
    vide = lire(client, h, jour="2026-12-17")
    assert vide["synthese"]["nb"] == 0 and vide["synthese"]["note_moyenne"] is None and vide["synthese"]["part_recommande"] is None
    assert vide["reponses"] == [] and vide["alertes"] == []


@pytest.mark.parametrize("filtre", [{"jour": "demain"}, {"offre": "AUTRE"}, {"type_client": "ROI"}, {"collaborateur": "x" * 121}])
def test_filtres_invalides_de_satisfaction(client, h, filtre):
    assert client.get("/api/admin/satisfaction", params=filtre, headers=h).status_code == 422
    assert client.get("/api/admin/satisfaction.csv", params=filtre, headers=h).status_code == 422


def test_satisfaction_dossier_purge_sans_nom_d_entreprise(client, h, reponses):
    client.sb.tables["rapports"].clear()  # purge à 30 jours : la réponse reste, plus l'entreprise
    out = lire(client, h)
    assert out["synthese"]["nb"] == 5 and {r["entreprise"] for r in out["reponses"]} == {None} and {r["ref"] for r in out["reponses"]} == {None}
    assert all(a["contact"] is None or a["contact"]["nom"] is None for a in out["alertes"])


def test_satisfaction_lisible_par_tous_les_roles_export_pour_les_conseillers(client, h, reponses, settings):
    settings.admin_accounts["lecture@dc-knowing.ci"] = {"secret": "mdp-lecture-seule", "totp": "", "role": "lecture"}
    lecture = auth(client.post("/api/admin/login", json={"email": "lecture@dc-knowing.ci", "password": "mdp-lecture-seule"}).cookies["ck_admin"])
    assert client.get("/api/admin/satisfaction", headers=lecture).status_code == 200
    assert client.get("/api/admin/satisfaction.csv", headers=lecture).status_code == 403
    client.cookies.clear()
    assert client.get("/api/admin/satisfaction").status_code == 401 and client.get("/api/admin/satisfaction.csv").status_code == 401
    assert client.get("/api/admin/satisfaction", headers=auth(client.sb.add_user("v@exemple.ci"))).status_code == 401


def test_export_csv_de_la_satisfaction(client, h, reponses):
    r = client.get("/api/admin/satisfaction.csv?type_client=ACTUEL", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "satisfaction_tous.csv" in r.headers["content-disposition"] and r.text.startswith("﻿")
    lignes = list(csv.reader(io.StringIO(r.text.lstrip("﻿")), delimiter=";"))
    entete, corps = lignes[0], [dict(zip(lignes[0], l, strict=True)) for l in lignes[1:]]
    assert entete[:4] == ["reference", "entreprise", "type_client", "offre"] and len(corps) == 2
    alpha = next(c for c in corps if c["entreprise"] == "Alpha SARL")
    assert alpha["attentes_2027"] == "'=1+1"  # anti-injection de formule
    assert alpha["points_forts"] == "accueil, reactivite" and alpha["accord_recontact"] == "1" and alpha["alerte"] == "0" and alpha["offre"] == "CGA"
    assert alpha["manque_actuel"] == "" and alpha["souhaite_rdv"] == ""  # une cellule vide reste vide
    assert next(c for c in corps if c["entreprise"] == "Beta SARL")["alerte"] == "1"
    assert "export_satisfaction" in actions(client)
    toutes = client.get("/api/admin/satisfaction.csv?jour=2026-12-16", headers=h)
    assert "satisfaction_2026-12-16.csv" in toutes.headers["content-disposition"] and len(toutes.text.strip().splitlines()) == 6


def test_reponses_du_visiteur_dans_la_fiche_du_dossier(client, h, reponses):
    avis = detail(client, h, reponses["alpha"])["satisfaction"]
    assert avis["type"] == "avis" and avis["note_globale"] == 5 and avis["points_forts"] == ["accueil", "reactivite"] and avis["accord_recontact"] is True
    attentes = detail(client, h, reponses["epsilon"])["satisfaction"]
    assert attentes["type"] == "attentes" and attentes["attentes_cabinet"] == ["conseil", "fiscalite"] and attentes["souhaite_rdv"] is True
    assert "note_globale" not in attentes
    assert detail(client, h, reponses["zeta"])["satisfaction"] is None  # cap 2027 seul : à lire dans le formulaire


# ------------------------------------------------------------------ unités
def test_csv_sur():
    assert [csv_sur(v) for v in ("=1+1", "+1", "-1", "@x", "\tx", "\rx", "normal", "", None, 5)] == ["'=1+1", "'+1", "'-1", "'@x", "'\tx", "'\rx", "normal", "", None, 5]


def test_export_csv_des_dossiers_laisse_les_cellules_vides_vides(client, tok, h):
    dossier(client, tok)
    ligne_csv = client.get("/api/admin/diagnostics.csv?jour=2026-12-16", headers=h).text.splitlines()[1].split(";")
    assert "'" not in "".join(ligne_csv[:3]) and ligne_csv[9] == ""  # performance : vide, pas « ' »


def test_fusion_des_blocs_et_de_la_tva():
    charge = {"obligations": {"a": "FAIT", "b": "PAS_FAIT"}, "activite": {"detail": True, "tva_exoneree": False}, "commune": "X", "cap_2027": None,
              "tva_exoneree": False}
    out = completion.fusionner(charge, {"obligations": {"b": "FAIT"}, "cap_2027": {"phrase": "p"}, "commune": None, "tva_exoneree": True})
    assert out["obligations"] == {"a": "FAIT", "b": "FAIT"} and out["cap_2027"] == {"phrase": "p"} and out["commune"] is None
    assert out["activite"] == {"detail": True, "tva_exoneree": True} and out["tva_exoneree"] is True
    assert completion.fusionner(charge, {"activite": {"tva_exoneree": "true"}})["tva_exoneree"] is True
    assert charge["obligations"] == {"a": "FAIT", "b": "PAS_FAIT"}  # l'entrée n'est pas modifiée


def test_champs_modifies_et_elements_manquants():
    avant = {"commune": "A", "obligations.x": None, "saisie_manuelle.N.CA": 1}
    apres = {"commune": "B", "obligations.x": "FAIT", "saisie_manuelle.N.CA": 1, "saisie_manuelle.N.ACH": 2}
    assert [(c["champ"], c["ancienne"], c["nouvelle"], c["par"]) for c in completion.champs_modifies(avant, apres, "u", "t")] == [
        ("commune", "A", "B", "u"), ("obligations.x", None, "FAIT", "u"), ("saisie_manuelle.N.ACH", None, 2, "u")]
    assert completion.elements_manquants(0, False, False, False) == [ELEMENT_DONNEES]
    assert completion.elements_manquants(1, False, False, False) == completion.elements_manquants(0, True, False, False) == []
    assert completion.elements_manquants(0, False, True, True) == [completion.REGENERER]
    assert completion.elements_manquants(0, False, False, True) == [ELEMENT_DONNEES, completion.REGENERER]


def test_synthese_sans_reponse_et_alerte_unitaire():
    assert satisfaction.synthese([])["nb"] == 0
    assert satisfaction.alerte({"note_globale": 2}) and satisfaction.alerte({"note_globale": 3, "note_recommandation": 6, "accord_recontact": True})
    assert not satisfaction.alerte({"note_globale": 3, "note_recommandation": 6}) and not satisfaction.alerte({})
    assert satisfaction.vue_dossier(None) is None and satisfaction.est_reponse({"type_client": "PROSPECT", "souhaite_rdv": False})
    assert satisfaction.a_rappeler({"cree_le": "pas une date", "accord_recontact": False}, None)["rappel_avant"] is None


# ------------------------------------------------------------------ ajout direct dans le stockage (plus de 4,5 Mo)
def envoyer_direct(client, h, job, *fichiers, deposer=True):
    """Étapes 1 à 3 du navigateur : jetons signés, dépôt dans Storage (simulé), confirmation."""
    r = client.post(url(job, "/documents/envoi"), json={"fichiers": [{"nom": n, "taille": len(d)} for n, d in fichiers]}, headers=h)
    if r.status_code != 200:
        return r
    autorises = r.json()["fichiers"]
    if deposer:
        for a, (_, d) in zip(autorises, fichiers):
            assert a["jeton"].startswith("jeton-envoi:documents/")
            client.sb.storage["documents"][a["chemin"]] = d
    return client.post(url(job, "/documents/confirmer"), json={"fichiers": [{"nom": a["nom"], "chemin": a["chemin"]} for a in autorises]},
                       headers=h)


def test_ajout_direct_d_un_gros_fichier(client, tok, h):
    job = dossier(client, tok)
    uid = client.sb.user_id(tok)
    gros = b"%PDF-1.4 " + b"0" * (6 * 1024 * 1024)  # 6 Mo : au-delà des 4,5 Mo d'une requête Vercel
    r = envoyer_direct(client, h, job, ("Bilan 2025.pdf", gros), ("balance.csv", CSV))
    assert r.status_code == 200, r.text
    vue = r.json()
    assert [(d["nom"], d["ajoute_par"]) for d in vue["documents"]] == [("Bilan 2025.pdf", "cabinet"), ("balance.csv", "cabinet")]
    docs = client.sb.tables["documents"]
    assert all(d["chemin"].startswith(f"{uid}/cabinet-") and d["rapport_id"] == job for d in docs)
    assert sorted(d["taille"] for d in docs) == sorted([len(gros), len(CSV)])
    assert any(a.startswith("ajout_documents") for a in actions(client, job))
    # une deuxième confirmation des mêmes chemins est refusée
    chemins = [{"nom": "x.pdf", "chemin": docs[0]["chemin"]}]
    assert client.post(url(job, "/documents/confirmer"), json={"fichiers": chemins}, headers=h).status_code == 422


def test_ajout_direct_refus(client, tok, h):
    job = dossier(client, tok)
    s = client.settings
    trop = b"a" * (s.max_upload_bytes + 1)
    r = client.post(url(job, "/documents/envoi"), json={"fichiers": [{"nom": "gros.pdf", "taille": len(trop)}]}, headers=h)
    assert r.status_code == 413 and "Mo maximum par fichier" in r.json()["detail"]
    r = client.post(url(job, "/documents/envoi"), json={"fichiers": [{"nom": "notes.txt", "taille": 3}]}, headers=h)
    assert r.status_code == 422
    # fichier jamais arrivé dans le stockage
    r = envoyer_direct(client, h, job, ("balance.csv", CSV), deposer=False)
    assert r.status_code == 422 and client.sb.tables["documents"] == []
    # chemin d'un autre client ou extension différente : refusé
    autre = client.sb.add_user("autre@exemple.ci")
    faux = f"{client.sb.user_id(autre)}/cabinet-00000000-0000-0000-0000-000000000000.csv"
    client.sb.storage["documents"][faux] = CSV
    r = client.post(url(job, "/documents/confirmer"), json={"fichiers": [{"nom": "b.csv", "chemin": faux}]}, headers=h)
    assert r.status_code == 422 and faux in client.sb.storage["documents"]
    # contenu actif : refusé et retiré du stockage
    r = envoyer_direct(client, h, job, ("macro.pdf", b"%PDF-1.4 /JavaScript (alert)"))
    assert r.status_code == 422 and client.sb.tables["documents"] == []
    assert [c for c in client.sb.storage["documents"] if c != faux] == []


def test_ajout_direct_reserve_aux_conseillers_en_ecriture(client, tok, h):
    job = dossier(client, tok)
    corps = {"fichiers": [{"nom": "b.csv", "taille": 3}]}
    assert client.post(url(job, "/documents/envoi"), json=corps).status_code in (401, 403)
    assert client.post(url(job, "/documents/confirmer"), json={"fichiers": []}).status_code in (401, 403)


def ligne_admin_documents(client, h, job):
    return [d["nom"] for d in client.get(f"/api/admin/diagnostics/{job}", headers=h).json()["documents"]]


def test_documents_du_visiteur_visibles_et_dossier_envoye_regenerable(client, tok, h):
    """Bilan déposé par le visiteur : visible dans l'espace conseiller après l'analyse ; un rapport déjà envoyé se modifie et se
    régénère, avec la lecture des documents, même une fois les fichiers bruts supprimés."""
    job = dossier(client, tok)
    televerser(client, h, job, ("balance.csv", CSV, "text/csv"))
    assert generer(client, h, job).json()["statut"] == "A_VALIDER"
    client.post(f"/api/admin/diagnostics/{job}/valider-envoi", headers=h)
    row = client.sb.tables["rapports"][0]
    row.update(etape="ENVOYE", statut="envoye", envoye_le=row.get("envoye_le") or "2026-12-18T10:00:00+00:00")
    client.sb.tables["documents"].clear()  # purge des fichiers bruts (24 h)
    client.sb.storage["documents"].clear()
    vue = corriger(client, h, job, saisie={"N": {"CA": 90_000_000}}).json()
    assert vue["statut"] == "A_COMPLETER" and vue["mode_donnees"] == "mixte"
    vue = generer(client, h, job).json()
    assert vue["statut"] == "A_VALIDER", vue
