"""Check-up 360 (9 décembre 2026) : dépôt aux champs facultatifs, chiffres saisis à la main, dossier « à compléter »,
enquête de satisfaction et attentes. Les anciens dépôts (tous les champs, 1 à 3 fichiers) restent valides."""
import copy

import pytest
from app import pipeline, report, saisie, satisfaction
from app.depot import ELEMENT_DONNEES, ELEMENTS_FORMULAIRE
from app.schemas import OBLIGATIONS_CODES, Attentes, Avis, DepotForm, SaisieManuelle
from conftest import EXEMPLE, FORM
from test_api import ADMIN, admin_headers, auth, client, deposer_fichier, tok, traiter  # noqa: F401 (fixtures)

# Chiffres d'un petit commerce, en F CFA : actif et passif de 50 millions
SAISIE = {"N": {"CA": "100 000 000", "ACH": 60_000_000, "PER": 15_000_000, "AUT": 10_000_000, "DOT": 3_000_000, "FIN": 1_000_000,
                "IMP": 2_000_000, "IMM": 20_000_000, "STK": 8_000_000, "CLI": 12_000_000, "TRA": 10_000_000,
                "CAP": 25_000_000, "EMP": 10_000_000, "FOU": 8_000_000, "FIS": 4_000_000, "DEC": 3_000_000},
          "N1": {"CA": 90_000_000}}


def post(client, token, retirer=(), **over):
    """Dépôt tel que l'envoie le formulaire 360 : champs de FORM (sauf `retirer`) ; `documents` seulement s'il est donné."""
    corps = {k: v for k, v in {**FORM, **over}.items() if k not in retirer}
    return client.post("/api/diagnostics", json=corps, headers=auth(token))


def avec_fichier(client, token, **over):
    return post(client, token, documents=[{"id": deposer_fichier(client.sb, token), "type": "balance"}], **over)


def rapport(client):
    return client.sb.tables["rapports"][0]


@pytest.fixture
def entrees_rapport(monkeypatch):
    """Entrées du rapport (data) de chaque traitement : le moteur reçoit les réponses élargies et le mode des données."""
    vues, construire = [], report.build_report

    def espion(settings, data, *args, **kw):
        vues.append(data)
        return construire(settings, data, *args, **kw)
    monkeypatch.setattr(report, "build_report", espion)
    return vues


FACULTATIFS = ("regime_fiscal", "fne", "statut_dgi", "statut_cnps", "statut_its", "statut_cmu", "statut_disa")


# ------------------------------------------------------------------ anciens dépôts et champs facultatifs
BLOCS_FORMULAIRE = tuple(cle for cle, _ in ELEMENTS_FORMULAIRE)
LIBELLES = dict(ELEMENTS_FORMULAIRE)


def test_depot_complet_avec_fichier_est_traite_sans_conseiller(client, tok):
    r = avec_fichier(client, tok)
    assert r.status_code == 202 and r.json()["a_completer"] is False and r.json()["elements_manquants"] == []
    row = rapport(client)
    assert row["mode_donnees"] == "fichiers" and row["saisie_manuelle"] is None and row["elements_manquants"] == []
    assert row["formulaire_origine"] == row["formulaire"]
    assert len(client.sb.tables["satisfaction"]) == 1  # le cap 2027 est répondu
    assert traiter(client, tok, r.json()["job_id"])["statut"] == "ENVOYE"


def test_ancien_depot_reste_accepte_mais_retenu_pour_le_cabinet(client, tok):
    """Format d'avant le 9 décembre : accepté, mais sans les nouvelles questions le dossier attend un conseiller."""
    r = avec_fichier(client, tok, retirer=BLOCS_FORMULAIRE)
    assert r.status_code == 202 and r.json()["a_completer"] is True
    assert r.json()["elements_manquants"] == list(LIBELLES.values())
    row = rapport(client)
    assert row["etape"] == "A_COMPLETER" and row["mode_donnees"] == "fichiers" and row["saisie_manuelle"] is None
    assert row["formulaire_origine"] == row["formulaire"] and client.sb.tables["satisfaction"] == []


@pytest.mark.parametrize("bloc", BLOCS_FORMULAIRE)
def test_question_sans_reponse_retient_le_dossier_meme_avec_fichier(client, tok, bloc):
    r = avec_fichier(client, tok, retirer=(bloc,))
    assert r.status_code == 202, r.text
    assert r.json()["a_completer"] is True and r.json()["elements_manquants"] == [LIBELLES[bloc]]
    job = r.json()["job_id"]
    row = rapport(client)
    assert row["etape"] == "A_COMPLETER" and row["statut"] == "a_completer" and row["donnees"]["validation_requise"] is True
    assert len(client.sb.tables["documents"]) == 1  # le fichier attend le conseiller
    assert client.post(f"/api/diagnostics/{job}/traiter", headers=auth(tok)).json() == {"etat": "termine"}
    assert client.llm.prompts == [] and rapport(client)["tentatives"] == 0  # aucun rapport ne part seul


@pytest.mark.parametrize("vide", [{"obligations": {}}, {"financement": {}}, {"financement": {"credit": "", "besoin": None}},
                                  {"cap_2027": {}}, {"cap_2027": {"categorie": "", "phrase": ""}}, {"forme_juridique": ""}])
def test_bloc_vide_compte_comme_sans_reponse(client, tok, vide):
    r = avec_fichier(client, tok, **vide)
    assert r.status_code == 202 and r.json()["a_completer"] is True and len(r.json()["elements_manquants"]) == 1


def test_je_ne_sais_pas_est_une_reponse(client, tok):
    r = avec_fichier(client, tok, obligations={"it_contrats": "NE_SAIT_PAS"}, regime_fiscal="NON_DISPONIBLE", statut_dgi="NON_DISPONIBLE")
    assert r.status_code == 202 and r.json()["a_completer"] is False and r.json()["elements_manquants"] == []


def test_conseiller_complete_les_blocs_puis_genere_sur_le_fichier_du_client(client, tok):
    job = avec_fichier(client, tok, retirer=("tranche_ca", "financement")).json()["job_id"]
    h = admin_headers(client)
    url = f"/api/admin/diagnostics/{job}"
    r = client.patch(url + "/reponses", json={"reponses": {"tranche_ca": "50_200"}}, headers=h)
    assert r.status_code == 200 and r.json()["elements_manquants"] == [LIBELLES["financement"]]
    r = client.patch(url + "/reponses", json={"reponses": {"financement": {"credit": "NON", "besoin": "NON"}}}, headers=h)
    assert r.status_code == 200 and r.json()["elements_manquants"] == [] and r.json()["statut"] == "A_COMPLETER"
    assert {c["champ"] for c in r.json()["champs_completes"]} == {"tranche_ca", "financement.credit", "financement.besoin"}
    r = client.post(url + "/generer", headers=h)
    assert r.status_code == 200 and r.json()["statut"] == "A_VALIDER" and client.llm.prompts  # lecture du fichier du client
    assert client.post(url + "/valider-envoi", headers=h).json()["statut"] == "ENVOYE"


@pytest.mark.parametrize("envoi", [{"retirer": FACULTATIFS}, dict.fromkeys(FACULTATIFS, ""), dict.fromkeys(FACULTATIFS)])
def test_champs_facultatifs_sans_reponse_valent_je_ne_sais_pas(client, tok, envoi):
    r = avec_fichier(client, tok, **envoi)
    assert r.status_code == 202, r.text
    form = rapport(client)["formulaire"]
    assert all(form[k] == "NE_SAIT_PAS" for k in ("regime_fiscal", "fne", "dgi", "cnps", "its", "cmu", "disa"))


def test_non_disponible_du_front_devient_je_ne_sais_pas(client, tok):
    assert avec_fichier(client, tok, fne="NON_DISPONIBLE", statut_dgi="NON_DISPONIBLE").status_code == 202
    assert rapport(client)["formulaire"]["fne"] == rapport(client)["formulaire"]["dgi"] == "NE_SAIT_PAS"


@pytest.mark.parametrize("manquant", ["raison_sociale", "secteur", "effectif", "contact_nom", "contact_telephone", "type_client",
                                      "consentement_artci"])
def test_champs_obligatoires_restent_obligatoires(client, tok, manquant):
    r = avec_fichier(client, tok, retirer=(manquant,))
    assert r.status_code == 422 and r.json()["detail"]


def test_jours_de_visite_toujours_obligatoires(client, tok):
    assert avec_fichier(client, tok, jours_visite=[], jour_evenement="2026-01-01").status_code == 422


# ------------------------------------------------------------------ nouveaux champs du formulaire
NOUVEAUX = {"commune": " Cocody ", "forme_juridique": "SARL", "tranche_ca": "50_200", "factures_mois": "MOINS_50",
            "activite": {"etablissements": True, "detail": True, "import_export": True},
            "obligations": {"it_contrats": "FAIT", "greffe_rccm": "PAS_FAIT", "douane_code": "PAS_CONCERNE", "artci_declaration": "NE_SAIT_PAS"},
            "financement": {"credit": "OUI", "mensualite": "1 500 000", "besoin": "TRESORERIE", "montant": 12_000_000, "factures_attente": "NON"},
            "cap_2027": {"categorie": "vendre_plus", "phrase": "Ouvrir une deuxième boutique"}}


def test_nouveaux_champs_acceptes_et_conserves(client, tok):
    r = avec_fichier(client, tok, **NOUVEAUX)
    assert r.status_code == 202, r.text
    form = rapport(client)["formulaire"]
    assert form["commune"] == "Cocody" and form["forme_juridique"] == "SARL" and form["tranche_ca"] == "50_200"
    assert form["activite"]["detail"] is True and form["activite"]["classee"] is False
    assert form["obligations"] == NOUVEAUX["obligations"]
    assert form["financement"] == {"credit": "OUI", "mensualite": 1_500_000, "besoin": "TRESORERIE", "montant": 12_000_000,
                                   "factures_attente": "NON"}
    assert form["cap_2027"]["categorie"] == "vendre_plus"
    assert rapport(client)["formulaire_origine"] == form  # réponses d'origine gardées telles quelles


def test_nouveaux_champs_vides_ou_absents_ne_bloquent_pas(client, tok):
    r = avec_fichier(client, tok, commune="", forme_juridique="", tranche_ca=None, factures_mois="", activite=None, obligations=None,
                     financement={"credit": "", "mensualite": "", "montant": None}, cap_2027="")
    assert r.status_code == 202, r.text
    form = rapport(client)["formulaire"]
    assert form["commune"] is None and form["obligations"] == {} and form["cap_2027"] is None
    assert form["financement"]["mensualite"] is None and form["activite"]["detail"] is False


def test_les_reponses_elargies_arrivent_dans_les_entrees_du_rapport(client, tok, entrees_rapport):
    job = avec_fichier(client, tok, **NOUVEAUX).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    formulaire = entrees_rapport[0]["formulaire"]
    assert formulaire["commune"] == "Cocody" and formulaire["regime_fiscal_declare"] == "REEL_SIMPLIFIE"
    assert formulaire["obligations"]["greffe_rccm"] == "PAS_FAIT" and formulaire["mode_donnees"] == "fichiers"
    assert formulaire["cap_2027"]["phrase"] == "Ouvrir une deuxième boutique"


@pytest.mark.parametrize("over, champ", [
    ({"obligations": {"it_inconnue": "FAIT"}}, "obligations"),
    ({"obligations": {"it_contrats": "PEUT_ETRE"}}, "obligations"),
    ({"obligations": ["it_contrats"]}, "obligations"),
    ({"forme_juridique": "GIE"}, "forme_juridique"),
    ({"tranche_ca": "BEAUCOUP"}, "tranche_ca"),
    ({"financement": {"mensualite": "beaucoup"}}, "financement"),
    ({"financement": {"montant": -5}}, "financement"),
    ({"cap_2027": {"categorie": "rever"}}, "cap_2027"),
    ({"cap_2027": {"phrase": "x" * 201}}, "cap_2027"),
])
def test_reponses_invalides_refusees_avec_le_champ_fautif(client, tok, over, champ):
    r = avec_fichier(client, tok, **over)
    assert r.status_code == 422 and any(e["champ"].startswith(champ) for e in r.json()["detail"])


def test_les_20_codes_d_obligation_sont_acceptes(client, tok):
    assert len(OBLIGATIONS_CODES) == 20
    r = avec_fichier(client, tok, obligations=dict.fromkeys(OBLIGATIONS_CODES, "FAIT"))
    assert r.status_code == 202 and len(rapport(client)["formulaire"]["obligations"]) == 20


def test_tva_exoneree_identique_a_la_racine_et_dans_activite():
    mod = dict(raison_sociale="Société X", secteur="Commerce et distribution", effectif=3, contact_nom="Awa K", contact_email="a@b.ci",
               contact_telephone="0767131993", type_client="PROSPECT", jour_evenement="2026-12-16", consentement=True)
    assert DepotForm(**mod, activite={"tva_exoneree": True}).tva_exoneree is True
    form = DepotForm(**mod, tva_exoneree=True)
    assert form.activite.tva_exoneree is True
    assert DepotForm(**mod).tva_exoneree is False


# ------------------------------------------------------------------ fichiers facultatifs
def test_api_fichiers_accepte_une_liste_vide_mais_garde_la_limite_haute(client, tok):
    assert client.post("/api/fichiers", json={"fichiers": []}, headers=auth(tok)).json() == {"fichiers": []}
    assert client.post("/api/fichiers", json={}, headers=auth(tok)).json() == {"fichiers": []}
    f = {"nom": "b.csv", "taille": 100, "categorie": "balance"}
    assert client.post("/api/fichiers", json={"fichiers": [f] * (client.settings.max_files + 1)}, headers=auth(tok)).status_code == 422
    assert client.post("/api/fichiers", json={"fichiers": "b.csv"}, headers=auth(tok)).status_code == 422


def test_documents_mal_formes_refuses(client, tok):
    assert post(client, tok, documents="b.csv").status_code == 422
    assert post(client, tok, documents=[{"id": "pas-un-uuid"}]).status_code == 422
    assert post(client, tok, documents=[{"id": "x"}] * (client.settings.max_files + 1)).status_code == 422


# ------------------------------------------------------------------ dossier sans fichier ni chiffre : à compléter
@pytest.mark.parametrize("docs", [{}, {"documents": []}, {"documents": None}])
def test_depot_sans_fichier_ni_chiffre_est_a_completer(client, tok, docs):
    r = post(client, tok, **docs)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["a_completer"] is True and body["elements_manquants"] == [ELEMENT_DONNEES]
    row = rapport(client)
    assert row["etape"] == "A_COMPLETER" and row["statut"] == "a_completer" and row["elements_manquants"] == [ELEMENT_DONNEES]
    assert row["journal"] and row["journal"][-1]["etape"] == "A_COMPLETER"
    assert any(a["action"] == "depot_incomplet" for a in client.sb.tables["audit_logs"])


def test_dossier_a_completer_visible_du_visiteur_et_jamais_traite(client, tok):
    job = post(client, tok).json()["job_id"]
    mes = client.get("/api/me/diagnostics", headers=auth(tok)).json()
    assert [d["statut"] for d in mes] == ["A_COMPLETER"] and mes[0]["job_id"] == job
    assert client.get(f"/api/diagnostics/{job}/journal", headers=auth(tok)).json()["statut"] == "A_COMPLETER"
    assert client.post(f"/api/diagnostics/{job}/traiter", headers=auth(tok)).json() == {"etat": "termine"}
    assert client.post("/api/worker", headers=auth("secret-cron-test")).json() == {"traite": None, "interrompus": 0}
    assert client.llm.prompts == [] and rapport(client)["tentatives"] == 0


def test_depot_a_completer_garde_les_autres_reponses_et_l_entretien(client, tok):
    r = post(client, tok, creneau_entretien={"jour": "2026-12-16", "heure": "09:00"}, **NOUVEAUX)
    assert r.status_code == 202 and r.json()["entretien_refuse"] is False
    assert rapport(client)["formulaire"]["obligations"]["greffe_rccm"] == "PAS_FAIT"


def test_admin_voit_le_mode_et_les_elements_manquants(client, tok):
    job = post(client, tok).json()["job_id"]
    h = auth(client.post("/api/admin/login", json=ADMIN).cookies["ck_admin"])
    liste = client.get("/api/admin/diagnostics", headers=h).json()
    assert "A_COMPLETER" in str(liste)
    detail = client.get(f"/api/admin/diagnostics/{job}", headers=h).json()
    assert detail["mode_donnees"] == "fichiers" and detail["elements_manquants"] == [ELEMENT_DONNEES] and detail["saisie_manuelle"] is None


# ------------------------------------------------------------------ chiffres saisis à la main
def test_saisie_seule_produit_un_rapport_sans_lecture_ni_ia(client, tok, entrees_rapport):
    r = post(client, tok, saisie_manuelle=SAISIE, documents=[])
    assert r.status_code == 202 and r.json()["a_completer"] is False and r.json()["elements_manquants"] == []
    row = rapport(client)
    assert row["mode_donnees"] == "saisie" and row["saisie_manuelle"]["N"]["CA"] == 100_000_000 and row["etape"] != "A_COMPLETER"
    assert traiter(client, tok, r.json()["job_id"])["statut"] == "ENVOYE"
    assert client.llm.prompts == []  # aucun appel IA : rien de saisi ne part vers un modèle
    res = row["donnees"]["resultat_ia"]
    assert res["modele"] == saisie.MODELE and res["partielle"] is False and 40 <= res["couverture_pct"] <= 100
    ca = res["ia"]["compte_resultat"]["chiffre_affaires_ht"]
    assert ca == {"valeur": 100_000_000.0, "confiance": 1.0, "sources": saisie.SOURCE}
    assert res["ia"]["compte_resultat"]["chiffre_affaires_n1"]["valeur"] == 90_000_000.0
    assert saisie.MENTION_SAISIE in res["ia"]["meta"]["warnings"]
    assert entrees_rapport[0]["formulaire"]["mode_donnees"] == "saisie"


def test_saisie_partielle_est_signalee_comme_telle(client, tok):
    job = post(client, tok, saisie_manuelle={"N": {"CA": 80_000_000, "ACH": 50_000_000}}).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    res = rapport(client)["donnees"]["resultat_ia"]
    assert res["partielle"] is True and res["couverture_pct"] < 60 and rapport(client)["lecture_partielle"] is True


def test_saisie_inexploitable_donne_un_message_clair(client, tok):
    job = post(client, tok, saisie_manuelle={"N": {"CA": -5}}).json()["job_id"]
    etat = traiter(client, tok, job)
    assert etat["statut"] == "ERREUR" and etat["message"] == pipeline.MSG_PUBLIC_SAISIE
    assert client.llm.prompts == []


def test_saisie_vide_ou_sans_montant_compte_pour_rien(client, tok):
    for saisie_vide in ({}, {"N": {}, "N1": {}}, {"N": {"CA": "", "ACH": None}}, None):
        client.sb.tables["rapports"].clear()
        r = post(client, tok, saisie_manuelle=saisie_vide)
        assert r.status_code == 202 and r.json()["a_completer"] is True, saisie_vide


def test_admin_relance_un_dossier_saisie_sans_fichier(client, tok):
    job = post(client, tok, saisie_manuelle={"N": {"CA": -5}}).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ERREUR"
    h = auth(client.post("/api/admin/login", json=ADMIN).cookies["ck_admin"])
    assert client.get(f"/api/admin/diagnostics/{job}", headers=h).json()["saisie_manuelle"]["N"] == {"CA": -5.0}
    assert client.post(f"/api/admin/diagnostics/{job}/relancer", headers=h).status_code != 409  # pas « fichiers supprimés »


@pytest.mark.parametrize("brut", [{"N": {"XXX": 1}}, {"N1": {"CA": "beaucoup"}}, {"N": {"CA": 10 ** 15}}, {"N": ["CA"]}, "texte"])
def test_saisie_invalide_refusee(client, tok, brut):
    r = post(client, tok, saisie_manuelle=brut)
    assert r.status_code == 422 and any(e["champ"].startswith("saisie_manuelle") for e in r.json()["detail"])


def test_erreurs_du_formulaire_et_de_la_saisie_sont_renvoyees_ensemble(client, tok):
    r = post(client, tok, secteur="Inconnu", saisie_manuelle={"N": {"XXX": 1}})
    champs = {e["champ"] for e in r.json()["detail"]}
    assert r.status_code == 422 and "secteur" in champs and any(c.startswith("saisie_manuelle") for c in champs)


def test_mode_mixte_les_chiffres_saisis_completent_les_fichiers(client, tok, entrees_rapport):
    saisi = {"N": {"CA": 111_000_000, "STK": 9_000_000}}
    r = avec_fichier(client, tok, saisie_manuelle=saisi)
    assert r.status_code == 202 and rapport(client)["mode_donnees"] == "mixte"
    assert traiter(client, tok, r.json()["job_id"])["statut"] == "ENVOYE"
    res = rapport(client)["donnees"]["resultat_ia"]
    assert res["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] == 111_000_000.0  # la saisie l'emporte sur la lecture
    assert res["ia"]["compte_resultat"]["chiffre_affaires_ht"]["sources"] == saisie.SOURCE
    assert any("complété par les chiffres déclarés" in w for w in res["ia"]["meta"]["warnings"])
    assert client.llm.prompts  # les fichiers, eux, passent par l'IA
    assert not any(m in p for p in client.llm.prompts for m in ("111000000", "111 000 000", "9000000"))  # rien de saisi vers l'IA
    assert entrees_rapport[0]["formulaire"]["mode_donnees"] == "mixte"


# ------------------------------------------------------------------ enquête de satisfaction, attentes, cap 2027
AVIS = {"note_globale": 4, "note_recommandation": 9, "points_forts": ["accueil", "reactivite"], "points_forts_libre": "Très disponibles",
        "a_ameliorer": ["delais"], "attentes_2027": "Un tableau de bord mensuel", "accord_recontact": True}
ATTENTES = {"attentes_cabinet": ["conseil", "fiscalite"], "comptable_actuel": "interne", "manque_actuel": "Du temps", "souhaite_rdv": True}


def lignes(client):
    return client.sb.tables["satisfaction"]


@pytest.mark.parametrize("type_client, offre", [("ACTUEL", "CGA"), ("REACTIVER", "CABINET")])
def test_avis_des_clients_enregistre_dans_satisfaction(client, tok, type_client, offre):
    job = avec_fichier(client, tok, type_client=type_client, avis=AVIS).json()["job_id"]
    (ligne,) = lignes(client)
    assert ligne["rapport_id"] == job and ligne["type_client"] == type_client and ligne["offre_actuelle"] == offre
    assert ligne["note_globale"] == 4 and ligne["note_recommandation"] == 9 and ligne["points_forts"] == ["accueil", "reactivite"]
    assert ligne["accord_recontact"] is True and ligne["user_id"] == client.sb.user_id(tok)
    assert "attentes_cabinet" not in ligne and ligne["jour_evenement"] == "2026-12-16"


def test_attentes_des_prospects_enregistrees(client, tok):
    avec_fichier(client, tok, type_client="PROSPECT", attentes=ATTENTES, avis=AVIS)  # l'avis d'un prospect est ignoré
    (ligne,) = lignes(client)
    assert ligne["type_client"] == "PROSPECT" and ligne["offre_actuelle"] is None
    assert ligne["attentes_cabinet"] == ["conseil", "fiscalite"] and ligne["comptable_actuel"] == "interne" and ligne["souhaite_rdv"] is True
    assert "note_globale" not in ligne


def test_attentes_d_un_client_actuel_ignorees(client, tok):
    avec_fichier(client, tok, retirer=("cap_2027",), type_client="ACTUEL", attentes=ATTENTES)
    assert lignes(client) == []


def test_cap_2027_seul_donne_une_ligne(client, tok):
    avec_fichier(client, tok, cap_2027={"categorie": "financement", "phrase": "Un prêt pour la machine"})
    (ligne,) = lignes(client)
    assert ligne["cap_2027_categorie"] == "financement" and ligne["cap_2027_phrase"] == "Un prêt pour la machine"
    assert ligne["type_client"] == "PROSPECT" and "note_globale" not in ligne


def test_avis_sans_reponse_ne_cree_pas_de_ligne(client, tok):
    avec_fichier(client, tok, type_client="ACTUEL", avis={"note_globale": "", "points_forts": [], "accord_recontact": False},
                 attentes={}, cap_2027={"categorie": "", "phrase": ""})
    assert lignes(client) == []


@pytest.mark.parametrize("cle, brut", [("avis", {"note_globale": 7}), ("avis", {"note_recommandation": 11}), ("avis", {"points_forts": ["a"] * 11}),
                                       ("attentes", {"attentes_cabinet": ["a", "b", "c", "d"]}),
                                       ("attentes", {"comptable_actuel": "mon beau-frère"})])
def test_avis_et_attentes_invalides_refuses(client, tok, cle, brut):
    r = avec_fichier(client, tok, type_client="ACTUEL" if cle == "avis" else "PROSPECT", **{cle: brut})
    assert r.status_code == 422 and any(e["champ"].startswith(cle) for e in r.json()["detail"])


def test_panne_de_la_table_satisfaction_ne_fait_pas_echouer_le_depot(client, tok):
    client.sb.satisfaction_fails = True
    r = avec_fichier(client, tok, type_client="ACTUEL", avis=AVIS)
    assert r.status_code == 202 and rapport(client)["id"] == r.json()["job_id"]
    assert lignes(client) == []


def test_satisfaction_ligne_pour_un_visiteur_sans_reponse():
    form = DepotForm(raison_sociale="Société X", secteur="Commerce et distribution", effectif=3, contact_nom="Awa K",
                     contact_email="a@b.ci", contact_telephone="0767131993", type_client="ACTUEL", jour_evenement="2026-12-16",
                     consentement=True)
    assert satisfaction.ligne(form, "r", "u", Avis(), Attentes()) is None
    assert satisfaction.ligne(form, "r", "u", None, None) is None


# ------------------------------------------------------------------ saisie : contrôles unitaires
def test_saisie_manuelle_normalise_les_montants():
    s = SaisieManuelle.model_validate({"N": {"CA": "1 250 000,6", "ACH": "", "PER": 5}, "N1": None})
    assert s.N == {"CA": 1_250_001.0, "PER": 5.0} and s.N1 == {} and not s.vide
    assert SaisieManuelle.model_validate({}).vide


def test_bilan_desequilibre_signale():
    ecart = saisie.controle_bilan({"N": {c: 10 for c in saisie.BILAN}})
    assert "déséquilibré" in ecart  # 40 d'actif pour 50 de passif : écart de 25 %
    juste = {"N": {"IMM": 20, "STK": 8, "CLI": 12, "TRA": 10, "CAP": 25, "EMP": 10, "FOU": 8, "FIS": 4, "DEC": 3}}
    assert saisie.controle_bilan(juste) is None
    assert saisie.controle_bilan({"N": {"IMM": 20}}) is None  # bilan non saisi en entier : pas de contrôle


def test_capitaux_propres_negatifs_acceptes_les_autres_postes_negatifs_ecartes():
    ia = {"compte_resultat": {}, "bilan": {"actif": {}, "passif": {}}}
    poses, avertissements = saisie.appliquer(ia, {"N": {"CAP": -4_000_000, "CA": -1, "STK": -1}})
    assert poses == ["capitaux_propres"] and ia["bilan"]["passif"]["capitaux_propres"]["valeur"] == -4_000_000.0
    assert len(avertissements) == 2


# ------------------------------------------------------------------ rapport Word : mention sur les chiffres déclarés
def _markdown(settings, mode):
    d = copy.deepcopy(EXEMPLE)
    if mode:
        d["formulaire"] = {**(d.get("formulaire") or {}), "mode_donnees": mode}
    return report._load_engine(settings)[0].rediger(d)[0]


def test_mention_sur_le_rapport_selon_le_mode_des_donnees(settings):
    gen = report._load_engine(settings)[0]
    assert gen.MENTION_DONNEES["saisie"] in _markdown(settings, "saisie")
    assert gen.MENTION_DONNEES["mixte"] in _markdown(settings, "mixte")
    sans = _markdown(settings, "fichiers")
    assert not any(m in sans for m in gen.MENTION_DONNEES.values()) and _markdown(settings, None) == sans
