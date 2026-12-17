"""Honoraire 2027 calculé (1 % du chiffre d'affaires, minimum 60 000 F par an) pour un client sans courrier d'honoraires établi :
le calcul, le champ facultatif « chiffre d'affaires exact » (dépôt, modification par un conseiller), le rangement dans le résumé du
rapport, les vues conseillers, la page 5 du rapport et la lecture du chiffre d'affaires dans le bilan.
Tous les noms et montants sont fictifs. Aucun appel à une vraie IA : le LLM est simulé (FakeLLM)."""
from __future__ import annotations

import copy
import csv
import io
import json
import re
from decimal import Decimal

import pytest
from app import completion, comprehension, extraction, honoraires_calcules, schemas
from app.honoraires_calcules import PLAFOND_CA, calculer, chiffre_d_affaires, honoraire_actuel_annuel, mensualiser
from app.readers import fit_budget
from app.schemas import HONORAIRE_ACTUEL_MAX, MONTANT_MAX, DepotForm
from conftest import EXEMPLE, FORM, FakeLLM
from test_api import ADMIN, admin_headers, auth, client, deposer_fichier, tok, traiter  # noqa: F401 (fixtures)
from test_chartes_etablies import ancien_client, charger, courrier_de, envoyer, pret_a_valider
from test_formulaire_360 import SAISIE, post
from test_rapport_6_pages import COUPON_COURT, courrier, donnees, pages, rediger

CLES_OBJET = {"statut", "motif", "source", "ca", "ca_documents", "ecart_pct", "annuel", "mensuel", "minimum_applique", "taux", "minimum", "plafond", "titre",
              "actuel_annuel", "actuel_mensuel", "calcule_annuel", "socle_mensuel", "total_mensuel", "total_annuel"}
MENSUEL_100K = {"montant": 100_000, "periode": "M"}  # un ancien client qui paie 100 000 F par mois (valeur fictive)


def espaces(texte: str) -> str:
    """Les montants du rapport s'impriment avec des espaces insécables : les tests les lisent comme des espaces simples."""
    return re.sub(r"[\s  ]+", " ", texte)


# ------------------------------------------------------------------ le calcul (fonction pure)
def test_constantes_du_bareme():
    assert (honoraires_calcules.TAUX, honoraires_calcules.MINIMUM_ANNUEL, PLAFOND_CA, honoraires_calcules.TOLERANCE_ECART) == (
        Decimal("0.01"), 60_000, 200_000_000, Decimal("0.10"))


@pytest.mark.parametrize("ca,annuel,mensuel,minimum", [
    (125_000_000, 1_250_000, 104_167, False),  # 1 % pile ; 1 250 000 / 12 = 104 166,67 -> 104 167
    (4_000_000, 60_000, 5_000, True),          # 1 % = 40 000 < 60 000 : le minimum s'applique
    (5_999_999, 60_000, 5_000, True),          # juste sous la frontière : 59 999,99 -> minimum
    (6_000_000, 60_000, 5_000, False),         # frontière : 1 % = 60 000 pile, ce n'est plus « le minimum » qui s'applique
    (6_000_001, 60_000, 5_000, False),         # 60 000,01 -> 60 000
    (200_000_000, 2_000_000, 166_667, False),  # dernier chiffre d'affaires au barème : 2 000 000 / 12 = 166 666,67
    (1, 60_000, 5_000, True),
])
def test_calcul_annuel_mensuel_minimum(ca, annuel, mensuel, minimum):
    h = calculer(ca, None)
    assert (h["statut"], h["annuel"], h["mensuel"], h["minimum_applique"]) == ("CALCULE", annuel, mensuel, minimum)


def test_arrondi_au_franc_moitie_vers_le_haut():
    """`round` de Python arrondit les moitiés au pair (60 000,5 -> 60 000) : le calcul, lui, arrondit vers le haut."""
    assert calculer(6_000_050, None)["annuel"] == 60_001      # 1 % = 60 000,50
    assert calculer(6_000_150, None)["annuel"] == 60_002      # 1 % = 60 001,50 : le pair serait 60 002, le haut aussi
    assert calculer(6_000_250, None)["annuel"] == 60_003      # 1 % = 60 002,50 : le pair donnerait 60 002
    assert round(60_002.5) == 60_002                          # le piège que le calcul évite
    # mensuel : 60 006 / 12 = 5 000,50 -> 5 001 (le pair donnerait 5 000)
    h = calculer(6_000_600, None)
    assert (h["annuel"], h["mensuel"]) == (60_006, 5_001)


def test_socle_des_applications_ajoute_au_total():
    """Socle des applications : 10 000 F par mois, ajouté à l'honoraire calculé (honoraire annuel et mensuel inchangés)."""
    assert honoraires_calcules.SOCLE_APPLICATIONS_MENSUEL == 10_000
    h = calculer(125_000_000, None)
    assert (h["annuel"], h["mensuel"], h["socle_mensuel"]) == (1_250_000, 104_167, 10_000)
    assert (h["total_mensuel"], h["total_annuel"]) == (114_167, 1_370_000)
    for autre in (calculer(None, None), calculer(250_000_000, None), calculer(50_000_000, 125_000_000),
                  calculer(5_000_000, None, actuel=MENSUEL_100K)):
        assert autre["statut"] != "CALCULE" and autre["total_mensuel"] is None and autre["total_annuel"] is None


def test_plafond_au_dela_de_200_millions_sur_devis():
    h = calculer(200_000_001, None)
    assert h["statut"] == "SUR_DEVIS" and h["ca"] == 200_000_001 and h["annuel"] is None and h["mensuel"] is None and h["motif"] is None
    assert calculer(10_000_000_000_000, None)["statut"] == "SUR_DEVIS"
    assert calculer(PLAFOND_CA, None)["statut"] == "CALCULE"


def test_objet_complet_json_et_types():
    h = calculer(125_000_000, None, "fichiers", "ACTUEL")
    assert set(h) == CLES_OBJET and json.loads(json.dumps(h)) == h
    assert (h["taux"], h["minimum"], h["plafond"]) == (0.01, 60_000, 200_000_000)
    assert all(isinstance(h[c], int) and not isinstance(h[c], bool) for c in ("ca", "annuel", "mensuel", "minimum", "plafond", "calcule_annuel"))
    assert (h["actuel_annuel"], h["actuel_mensuel"], h["calcule_annuel"]) == (None, None, 1_250_000)
    for h in (calculer(None, None), calculer(250_000_000, None), calculer(50_000_000, 125_000_000)):
        assert set(h) == CLES_OBJET and json.loads(json.dumps(h)) == h


@pytest.mark.parametrize("valeur", [None, "", "abc", "125 000 000", "NON_DISPONIBLE", 0, -1, -125_000_000, True, False, float("nan"), float("inf"),
                                    -0.4, 0.4, MONTANT_MAX + 1, [], {}, object()])
def test_chiffre_invalide_est_ignore_sans_exception(valeur):
    assert chiffre_d_affaires(valeur) is None
    h = calculer(valeur, valeur)
    assert (h["statut"], h["motif"], h["ca"], h["annuel"]) == ("A_CALCULER", "ABSENT", None, None)


def test_chiffre_valide_et_decimaux_de_l_ia():
    assert chiffre_d_affaires(1) == 1 and chiffre_d_affaires(MONTANT_MAX) == MONTANT_MAX and chiffre_d_affaires(Decimal("125000000")) == 125_000_000
    assert chiffre_d_affaires(125_000_000.0) == 125_000_000
    assert chiffre_d_affaires(100.5) == 101 and chiffre_d_affaires(0.5) == 1  # un décimal lu par l'IA : au franc, moitié vers le haut
    assert calculer(None, 125_000_000.4)["ca"] == 125_000_000


def test_un_chiffre_invalide_n_empeche_pas_l_autre():
    assert calculer("abc", 125_000_000)["ca"] == 125_000_000
    assert calculer(-5, 125_000_000, "saisie")["source"] == "SAISIE"
    assert calculer(125_000_000, "abc")["source"] == "DECLARE"


@pytest.mark.parametrize("mode,source", [("fichiers", "DOCUMENTS"), ("mixte", "DOCUMENTS"), ("saisie", "SAISIE"), (None, "DOCUMENTS")])
def test_source_du_chiffre_analyse(mode, source):
    h = calculer(None, 125_000_000, mode)
    assert (h["statut"], h["source"], h["ca"], h["ca_documents"]) == ("CALCULE", source, 125_000_000, 125_000_000)


def test_le_chiffre_ecrit_par_le_client_fait_foi_et_garde_celui_des_documents():
    h = calculer(125_000_000, None)
    assert (h["source"], h["ca"], h["ca_documents"], h["ecart_pct"]) == ("DECLARE", 125_000_000, None, None)
    h = calculer(120_000_000, 125_000_000, "fichiers")  # écart de 4 % : le chiffre écrit est retenu
    assert (h["statut"], h["source"], h["ca"], h["ca_documents"], h["ecart_pct"], h["annuel"]) == ("CALCULE", "DECLARE", 120_000_000, 125_000_000, 4.0, 1_200_000)


def test_ecart_de_dix_pour_cent_pile_est_tolere_au_dela_a_calculer():
    pile = calculer(110_000_000, 100_000_000)    # écart = 10 % du chiffre des documents, exactement
    assert (pile["statut"], pile["source"], pile["ca"], pile["ecart_pct"]) == ("CALCULE", "DECLARE", 110_000_000, 10.0)
    bas = calculer(90_000_000, 100_000_000)
    assert (bas["statut"], bas["ca"], bas["ecart_pct"]) == ("CALCULE", 90_000_000, 10.0)
    au_dela = calculer(110_000_001, 100_000_000)  # un franc de plus : 10,0000001 %
    assert (au_dela["statut"], au_dela["motif"], au_dela["ca"], au_dela["source"], au_dela["annuel"]) == ("A_CALCULER", "ECART", None, None, None)
    assert au_dela["ecart_pct"] == 10.0 and au_dela["ca_documents"] == 100_000_000
    assert calculer(89_999_999, 100_000_000)["motif"] == "ECART"


def test_ecart_important_a_calculer_et_chiffre_documents_conserve():
    h = calculer(50_000_000, 125_000_000, "fichiers", "ACTUEL")
    assert (h["statut"], h["motif"], h["ecart_pct"], h["ca_documents"], h["mensuel"]) == ("A_CALCULER", "ECART", 60.0, 125_000_000, None)


def test_ecart_prioritaire_sur_le_plafond():
    h = calculer(300_000_000, 100_000_000)
    assert (h["statut"], h["motif"]) == ("A_CALCULER", "ECART")  # on ne chiffre rien tant que les deux chiffres se contredisent


def test_aucun_chiffre_a_calculer_motif_absent():
    h = calculer(None, None, "fichiers", "PROSPECT")
    assert (h["statut"], h["motif"], h["ca"], h["ca_documents"], h["ecart_pct"], h["annuel"]) == ("A_CALCULER", "ABSENT", None, None, None, None)


@pytest.mark.parametrize("type_client,titre", [("ACTUEL", "Votre charte d'honoraires 2027"), ("REACTIVER", "Votre charte d'honoraires 2027"),
                                                ("PROSPECT", "Votre offre DC-KNOWING"), (None, "Votre offre DC-KNOWING"), ("INCONNU", "Votre offre DC-KNOWING")])
def test_titre_selon_le_type_de_client(type_client, titre):
    assert calculer(125_000_000, None, None, type_client)["titre"] == titre
    assert calculer(None, None, None, type_client)["titre"] == titre


def test_pas_de_montant_hors_bareme():
    """Jamais de frais d'entrée ni de frais hors honoraires : l'objet ne porte que les clés du contrat."""
    assert set(calculer(125_000_000, None)) == CLES_OBJET


# ------------------------------------------------------------------ honoraire actuel du client (avenant du 17 décembre)
@pytest.mark.parametrize("actuel,annuel,mensuel", [
    ({"montant": 100_000, "periode": "M"}, 1_200_000, 100_000),   # par mois : x 12
    ({"montant": 1_200_000, "periode": "A"}, 1_200_000, 100_000),  # par an : tel quel
    ({"montant": 100_000}, 1_200_000, 100_000),                    # période absente : par mois (convention du portefeuille)
    ({"montant": 1_000_000, "periode": "A"}, 1_000_000, 83_333),   # 83 333,33 -> 83 333
    ({"montant": 1_000_006, "periode": "A"}, 1_000_006, 83_334),   # 83 333,83 -> 83 334
    ({"montant": 6, "periode": "A"}, 6, 1),                        # 0,5 -> 1 : « moitié vers le haut » (le pair donnerait 0)
    ({"montant": 30, "periode": "A"}, 30, 3),                      # 2,5 -> 3 (le pair donnerait 2)
    ({"montant": 5_001, "periode": "M"}, 60_012, 5_001),
    ({"montant": 100_000_000_000, "periode": "A"}, 100_000_000_000, 8_333_333_333),
    ({"montant": 100_000, "periode": "m"}, 1_200_000, 100_000),    # tolérant sur la casse (le schéma range toujours M ou A)
])
def test_honoraire_actuel_conversion_mensuel_annuel_et_arrondi(actuel, annuel, mensuel):
    h = calculer(125_000_000, None, "fichiers", "ACTUEL", actuel)
    assert (h["actuel_annuel"], h["actuel_mensuel"]) == (annuel, mensuel)
    assert honoraire_actuel_annuel(actuel) == annuel and mensualiser(annuel) == mensuel


@pytest.mark.parametrize("actuel", [None, "", "100000", 100_000, [100_000], {}, {"montant": None}, {"montant": 0}, {"montant": -5},
                                    {"montant": True}, {"montant": "abc"}, {"montant": "100000"}, {"montant": 1.5},
                                    {"montant": HONORAIRE_ACTUEL_MAX + 1}, {"montant": 100_000, "periode": "X"}, {"montant": 100_000, "periode": "mois"}])
def test_honoraire_actuel_invalide_est_ignore_sans_exception(actuel):
    h = calculer(125_000_000, None, "fichiers", "ACTUEL", actuel)
    assert (h["actuel_annuel"], h["actuel_mensuel"]) == (None, None)
    assert (h["statut"], h["annuel"]) == ("CALCULE", 1_250_000) and h["calcule_annuel"] == 1_250_000


def test_sans_honoraire_actuel_rien_ne_change():
    h = calculer(125_000_000, None)
    assert (h["actuel_annuel"], h["actuel_mensuel"], h["statut"], h["motif"]) == (None, None, "CALCULE", None)


def test_bareme_inferieur_a_l_honoraire_actuel_ne_chiffre_rien():
    """Le cas du dirigeant : un client qui paie 100 000 F par mois avec 5 M de chiffre d'affaires (barème : 60 000 F par an)."""
    h = calculer(5_000_000, None, "fichiers", "ACTUEL", MENSUEL_100K)
    assert (h["statut"], h["motif"], h["annuel"], h["mensuel"]) == ("A_CALCULER", "INFERIEUR_ACTUEL", None, None)
    assert (h["calcule_annuel"], h["actuel_annuel"], h["actuel_mensuel"], h["ca"], h["source"]) == (60_000, 1_200_000, 100_000, 5_000_000, "DECLARE")
    assert h["minimum_applique"] is True and h["titre"] == "Votre charte d'honoraires 2027" and set(h) == CLES_OBJET
    assert json.loads(json.dumps(h)) == h


def test_bareme_egal_ou_superieur_a_l_honoraire_actuel_reste_calcule():
    egal = calculer(125_000_000, None, None, "ACTUEL", {"montant": 1_250_000, "periode": "A"})
    assert (egal["statut"], egal["annuel"], egal["calcule_annuel"], egal["actuel_annuel"]) == ("CALCULE", 1_250_000, 1_250_000, 1_250_000)
    un_franc_de_plus = calculer(125_000_000, None, None, "ACTUEL", {"montant": 1_250_001, "periode": "A"})
    assert (un_franc_de_plus["statut"], un_franc_de_plus["motif"], un_franc_de_plus["calcule_annuel"]) == ("A_CALCULER", "INFERIEUR_ACTUEL", 1_250_000)
    plus_bas = calculer(125_000_000, None, None, "ACTUEL", MENSUEL_100K)  # 1 250 000 > 1 200 000
    assert (plus_bas["statut"], plus_bas["annuel"], plus_bas["mensuel"], plus_bas["actuel_mensuel"]) == ("CALCULE", 1_250_000, 104_167, 100_000)


def test_le_minimum_du_bareme_se_compare_aussi_a_l_honoraire_actuel():
    assert calculer(4_000_000, None, None, "ACTUEL", {"montant": 60_000, "periode": "A"})["statut"] == "CALCULE"  # 60 000 = 60 000
    assert calculer(4_000_000, None, None, "ACTUEL", {"montant": 60_001, "periode": "A"})["motif"] == "INFERIEUR_ACTUEL"


def test_honoraire_actuel_ne_passe_jamais_devant_les_autres_motifs():
    """INFERIEUR_ACTUEL ne vaut que si le statut serait CALCULE : SUR_DEVIS, ECART et ABSENT passent avant."""
    enorme = {"montant": 50_000_000_000, "periode": "A"}
    sur_devis = calculer(250_000_000, None, None, "ACTUEL", enorme)
    assert (sur_devis["statut"], sur_devis["motif"], sur_devis["calcule_annuel"], sur_devis["actuel_annuel"]) == ("SUR_DEVIS", None, None, 50_000_000_000)
    ecart = calculer(50_000_000, 125_000_000, "fichiers", "ACTUEL", enorme)
    assert (ecart["statut"], ecart["motif"], ecart["calcule_annuel"], ecart["actuel_annuel"]) == ("A_CALCULER", "ECART", None, 50_000_000_000)
    absent = calculer(None, None, None, "ACTUEL", enorme)
    assert (absent["statut"], absent["motif"], absent["calcule_annuel"], absent["actuel_annuel"]) == ("A_CALCULER", "ABSENT", None, 50_000_000_000)


def test_honoraire_actuel_d_un_prospect_suit_la_meme_regle():
    h = calculer(5_000_000, None, None, "PROSPECT", MENSUEL_100K)
    assert (h["motif"], h["titre"]) == ("INFERIEUR_ACTUEL", "Votre offre DC-KNOWING")


# ------------------------------------------------------------------ le champ facultatif « chiffre d'affaires exact »
def depot_form(**over) -> DepotForm:
    base = {"raison_sociale": "Société Exemple SARL", "secteur": "Commerce et distribution", "effectif": 15, "contact_nom": "Awa Exemple",
            "contact_email": "x@exemple.ci", "contact_telephone": "07 00 00 00 00", "type_client": "PROSPECT", "jour_evenement": "2026-12-16",
            "regime_fiscal": "REEL_SIMPLIFIE", "fne": "NON_ACTIVE", "dgi": "A_JOUR", "cnps": "A_JOUR", "its": "A_JOUR", "cmu": "A_JOUR",
            "disa": "A_JOUR", "tva_exoneree": False, "consentement": True}
    return DepotForm(**{**base, **over})


@pytest.mark.parametrize("valeur,attendu", [(125_000_000, 125_000_000), ("125000000", 125_000_000), ("125 000 000", 125_000_000),
                                            ("125 000 000", 125_000_000), (1, 1), (MONTANT_MAX, MONTANT_MAX), (125_000_000.0, 125_000_000),
                                            (None, None), ("", None), ("   ", None), (0, None), ("0", None)])
def test_schema_accepte_ou_ignore(valeur, attendu):
    assert depot_form(ca_exact=valeur).ca_exact == attendu
    assert depot_form().ca_exact is None


@pytest.mark.parametrize("valeur", [-1, "-5", -125_000_000, MONTANT_MAX + 1, "abc", "12,5 M", True, [1], {"a": 1}])
def test_schema_refuse_negatif_hors_borne_et_texte(valeur):
    with pytest.raises(ValueError):
        depot_form(ca_exact=valeur)


def test_post_depot_ca_exact_stocke_dans_le_formulaire(client, tok):
    r = post(client, tok, ca_exact="125 000 000")
    assert r.status_code == 202, r.text
    row = client.sb.tables["rapports"][0]
    assert row["formulaire"]["ca_exact"] == 125_000_000 and row["formulaire_origine"]["ca_exact"] == 125_000_000
    r = post(client, client.sb.add_user("b@exemple.ci"), ca_exact=0)  # 0 = pas de valeur
    assert r.status_code == 202 and client.sb.tables["rapports"][1]["formulaire"]["ca_exact"] is None
    r = post(client, client.sb.add_user("c@exemple.ci"), retirer=("ca_exact",))
    assert r.status_code == 202 and client.sb.tables["rapports"][2]["formulaire"]["ca_exact"] is None


@pytest.mark.parametrize("valeur", [-1, MONTANT_MAX + 1, "abc", True])
def test_post_depot_ca_exact_invalide_est_refuse(client, tok, valeur):
    r = post(client, tok, ca_exact=valeur)
    assert r.status_code == 422 and client.sb.tables["rapports"] == []


def test_ca_exact_ne_retient_jamais_un_dossier_ni_ne_change_la_validation(client, tok):
    """Facultatif : absent il ne retient rien ; un prospect reste envoyé tout seul ; un ancien client reste soumis à validation."""
    prospect = post(client, tok, saisie_manuelle=SAISIE, ca_exact=125_000_000)
    assert prospect.status_code == 202 and prospect.json()["a_completer"] is False and prospect.json()["elements_manquants"] == []
    assert traiter(client, tok, prospect.json()["job_id"])["statut"] == "ENVOYE"  # envoi automatique inchangé
    ancien = ancien_client(client, client.sb.add_user("ancien@exemple.ci"), ca_exact=125_000_000)
    ligne_ancien = next(r for r in client.sb.tables["rapports"] if r["id"] == ancien)
    assert ligne_ancien["donnees"]["validation_requise"] is True  # la règle des anciens clients ne change pas


def test_ca_exact_arrive_dans_les_donnees_du_rapport(client, tok, monkeypatch):
    from app import report
    vues = []
    construire = report.build_report

    def espion(settings, data, *args, **kw):
        vues.append(data)
        return construire(settings, data, *args, **kw)
    monkeypatch.setattr(report, "build_report", espion)
    job = post(client, tok, saisie_manuelle=SAISIE, ca_exact=125_000_000).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    assert vues[0]["formulaire"]["ca_exact"] == 125_000_000


# ------------------------------------------------------------------ le conseiller modifie le chiffre d'affaires exact
@pytest.fixture
def h(client):
    return admin_headers(client)


def ligne(client, job):
    return next(r for r in client.sb.tables["rapports"] if r["id"] == job)


def url(job, suite=""):
    return f"/api/admin/diagnostics/{job}{suite}"


def corriger(client, h, job, reponses):
    return client.patch(url(job, "/reponses"), json={"reponses": reponses}, headers=h)


def test_conseiller_ajoute_modifie_et_efface_le_chiffre_avec_audit(client, tok, h):
    job = post(client, tok).json()["job_id"]
    vide = client.get(url(job), headers=h).json()
    assert vide["formulaire"]["ca_exact"] is None and vide["honoraire_calcule"] is None

    r = corriger(client, h, job, {"ca_exact": 125_000_000})
    assert r.status_code == 200, r.text
    assert r.json()["formulaire"]["ca_exact"] == 125_000_000 and ligne(client, job)["formulaire"]["ca_exact"] == 125_000_000
    assert ligne(client, job)["formulaire_origine"]["ca_exact"] is None  # la valeur déposée par le visiteur est conservée
    champs = {c["champ"]: c for c in r.json()["champs_completes"]}
    assert "ca_exact" in champs and champs["ca_exact"]["par"] == ADMIN["email"]
    audit = [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]
    assert "completion_reponses : ca_exact" in audit

    assert corriger(client, h, job, {"ca_exact": "130 000 000"}).json()["formulaire"]["ca_exact"] == 130_000_000
    for efface in (None, ""):
        corriger(client, h, job, {"ca_exact": 125_000_000})
        r = corriger(client, h, job, {"ca_exact": efface})
        assert r.status_code == 200 and r.json()["formulaire"]["ca_exact"] is None
    assert [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job].count("completion_reponses : ca_exact") >= 4


@pytest.mark.parametrize("valeur", [-5, MONTANT_MAX + 1, "abc", True])
def test_conseiller_ne_peut_pas_saisir_un_chiffre_invalide(client, tok, h, valeur):
    job = post(client, tok).json()["job_id"]
    r = corriger(client, h, job, {"ca_exact": valeur})
    assert r.status_code == 422 and ligne(client, job)["formulaire"]["ca_exact"] is None


def test_valeur_inchangee_n_est_pas_tracee(client, tok, h):
    job = post(client, tok, ca_exact=125_000_000).json()["job_id"]
    corriger(client, h, job, {"ca_exact": 125_000_000})
    assert "completion_reponses : ca_exact" not in [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]


def test_ca_exact_est_une_cle_de_reponse_reconnue():
    assert "ca_exact" in completion.CLES_REPONSES


# ------------------------------------------------------------------ honoraire actuel : schéma, dépôt, modification par le conseiller
@pytest.mark.parametrize("valeur,attendu", [
    ({"montant": 100_000, "periode": "M"}, {"montant": 100_000, "periode": "M"}),
    ({"montant": 1_200_000, "periode": "A"}, {"montant": 1_200_000, "periode": "A"}),
    ({"montant": "100 000", "periode": "m"}, {"montant": 100_000, "periode": "M"}),
    ({"montant": "100\u00a0000"}, {"montant": 100_000, "periode": "M"}),                     # période absente : par mois
    ({"montant": 100_000, "periode": ""}, {"montant": 100_000, "periode": "M"}),
    ({"montant": 100_000, "periode": None}, {"montant": 100_000, "periode": "M"}),
    ({"montant": HONORAIRE_ACTUEL_MAX, "periode": "A"}, {"montant": HONORAIRE_ACTUEL_MAX, "periode": "A"}),
    ({"montant": 1, "periode": "A"}, {"montant": 1, "periode": "A"}),
    (None, None), ("", None), ("  ", None), ({}, None), ({"montant": ""}, None), ({"montant": None, "periode": "A"}, None), ({"montant": 0, "periode": "A"}, None),
    ({"montant": "0"}, None)])
def test_schema_honoraire_actuel_accepte_ou_ignore(valeur, attendu):
    assert depot_form(honoraire_actuel=valeur).honoraire_actuel == attendu
    assert depot_form().honoraire_actuel is None


@pytest.mark.parametrize("valeur", [{"montant": HONORAIRE_ACTUEL_MAX + 1}, {"montant": -1}, {"montant": "-100000"}, {"montant": "abc"}, {"montant": True},
                                    {"montant": 100_000, "periode": "X"}, {"montant": 100_000, "periode": "mois"}, {"montant": 100_000, "periode": 12},
                                    {"montant": "", "periode": "X"}, 100_000, "100000", [100_000], True])
def test_schema_honoraire_actuel_refuse_hors_borne_periode_inconnue_et_texte(valeur):
    with pytest.raises(ValueError):
        depot_form(honoraire_actuel=valeur)


def test_post_depot_honoraire_actuel_stocke_dans_le_formulaire(client, tok):
    r = post(client, tok, type_client="ACTUEL", honoraire_actuel={"montant": "100 000", "periode": "M"})
    assert r.status_code == 202, r.text
    row = client.sb.tables["rapports"][0]
    assert row["formulaire"]["honoraire_actuel"] == MENSUEL_100K and row["formulaire_origine"]["honoraire_actuel"] == MENSUEL_100K
    r = post(client, client.sb.add_user("b@exemple.ci"), type_client="ACTUEL", honoraire_actuel={"montant": 0, "periode": "A"})
    assert r.status_code == 202 and client.sb.tables["rapports"][1]["formulaire"]["honoraire_actuel"] is None
    r = post(client, client.sb.add_user("c@exemple.ci"), type_client="ACTUEL", retirer=("honoraire_actuel",))
    assert r.status_code == 202 and client.sb.tables["rapports"][2]["formulaire"]["honoraire_actuel"] is None


@pytest.mark.parametrize("valeur", [{"montant": HONORAIRE_ACTUEL_MAX + 1, "periode": "M"}, {"montant": -1}, {"montant": 100_000, "periode": "X"}, "abc", 100_000])
def test_post_depot_honoraire_actuel_invalide_est_refuse(client, tok, valeur):
    r = post(client, tok, type_client="ACTUEL", honoraire_actuel=valeur)
    assert r.status_code == 422 and client.sb.tables["rapports"] == [] and any(e["champ"].startswith("honoraire_actuel") for e in r.json()["detail"])


def test_honoraire_actuel_ne_retient_jamais_un_dossier_ni_ne_change_la_validation(client, tok):
    ancien = ancien_client(client, tok, honoraire_actuel=MENSUEL_100K, ca_exact=5_000_000)
    ligne_ancien = next(r for r in client.sb.tables["rapports"] if r["id"] == ancien)
    assert ligne_ancien["donnees"]["validation_requise"] is True and ligne_ancien["elements_manquants"] == []  # validation des anciens clients inchangée
    jeton = client.sb.add_user("prospect@exemple.ci")
    prospect = post(client, jeton, saisie_manuelle=SAISIE, honoraire_actuel=MENSUEL_100K)
    assert prospect.status_code == 202 and prospect.json()["a_completer"] is False
    assert traiter(client, jeton, prospect.json()["job_id"])["statut"] == "ENVOYE"  # le prospect reste envoyé tout seul


def test_honoraire_actuel_arrive_dans_les_donnees_du_rapport(client, tok, monkeypatch):
    from app import report
    vues = []
    construire = report.build_report

    def espion(settings, data, *args, **kw):
        vues.append(data)
        return construire(settings, data, *args, **kw)
    monkeypatch.setattr(report, "build_report", espion)
    job = post(client, tok, saisie_manuelle=SAISIE, honoraire_actuel=MENSUEL_100K).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    assert vues[0]["formulaire"]["honoraire_actuel"] == MENSUEL_100K


def test_conseiller_ajoute_modifie_et_efface_l_honoraire_actuel_avec_audit(client, tok, h):
    job = post(client, tok, type_client="ACTUEL").json()["job_id"]
    vue = client.get(url(job), headers=h).json()
    assert vue["formulaire"]["honoraire_actuel"] is None and vue["honoraire_actuel"] is None and vue["ca_exact"] is None

    r = corriger(client, h, job, {"honoraire_actuel": {"montant": "100 000", "periode": "M"}, "ca_exact": 5_000_000})
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["formulaire"]["honoraire_actuel"] == MENSUEL_100K and corps["honoraire_actuel"] == MENSUEL_100K
    assert corps["formulaire"]["ca_exact"] == 5_000_000 and corps["ca_exact"] == 5_000_000
    assert ligne(client, job)["formulaire_origine"]["honoraire_actuel"] is None  # la valeur déposée par le visiteur est conservée
    champs = {c["champ"]: c for c in corps["champs_completes"]}
    assert champs["honoraire_actuel"]["nouvelle"] == MENSUEL_100K and champs["honoraire_actuel"]["par"] == ADMIN["email"]
    audit = [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]
    assert any(a.startswith("completion_reponses : ") and "honoraire_actuel" in a and "ca_exact" in a for a in audit)  # champ par champ

    r = corriger(client, h, job, {"honoraire_actuel": {"montant": 1_500_000, "periode": "A"}})  # le bloc est remplacé en entier
    assert r.json()["formulaire"]["honoraire_actuel"] == {"montant": 1_500_000, "periode": "A"}
    for efface in (None, ""):
        corriger(client, h, job, {"honoraire_actuel": MENSUEL_100K})
        r = corriger(client, h, job, {"honoraire_actuel": efface})
        assert r.status_code == 200 and r.json()["formulaire"]["honoraire_actuel"] is None and r.json()["honoraire_actuel"] is None
    assert "completion_reponses : honoraire_actuel" in [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]


@pytest.mark.parametrize("valeur", [{"montant": HONORAIRE_ACTUEL_MAX + 1}, {"montant": -5}, {"montant": 100_000, "periode": "X"}, "abc", 100_000])
def test_conseiller_ne_peut_pas_saisir_un_honoraire_actuel_invalide(client, tok, h, valeur):
    job = post(client, tok, type_client="ACTUEL").json()["job_id"]
    r = corriger(client, h, job, {"honoraire_actuel": valeur})
    assert r.status_code == 422 and ligne(client, job)["formulaire"]["honoraire_actuel"] is None


def test_le_conseiller_peut_saisir_l_honoraire_actuel_d_un_prospect(client, tok, h):
    job = post(client, tok).json()["job_id"]
    assert corriger(client, h, job, {"honoraire_actuel": MENSUEL_100K}).json()["formulaire"]["honoraire_actuel"] == MENSUEL_100K


def test_valeur_inchangee_de_l_honoraire_actuel_n_est_pas_tracee(client, tok, h):
    job = post(client, tok, type_client="ACTUEL", honoraire_actuel=MENSUEL_100K).json()["job_id"]
    corriger(client, h, job, {"honoraire_actuel": {"montant": 100_000, "periode": "M"}})
    assert "completion_reponses : honoraire_actuel" not in [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]


def test_liste_admin_expose_ca_exact_et_honoraire_actuel(client, tok, h):
    post(client, tok, type_client="ACTUEL", ca_exact=5_000_000, honoraire_actuel=MENSUEL_100K)
    post(client, client.sb.add_user("sans@exemple.ci"))
    en_liste = client.get("/api/admin/diagnostics", headers=h).json()
    avec = next(d for d in en_liste if d["ca_exact"] == 5_000_000)
    assert avec["honoraire_actuel"] == MENSUEL_100K
    sans = next(d for d in en_liste if d["ca_exact"] is None)
    assert sans["honoraire_actuel"] is None


# ------------------------------------------------------------------ à la génération : honoraire rangé dans le résumé
def generer(client, h, job):
    return client.post(url(job, "/generer"), headers=h)


def dossier_genere(client, tok, h, **over) -> str:
    """Dossier déposé sans chiffres, complété par un conseiller avec une saisie (CA 100 000 000, mode « saisie ») puis généré : en attente
    de validation (le parcours des dossiers à compléter, où le rapport est généré par le conseiller)."""
    job = post(client, tok, **over).json()["job_id"]
    assert client.patch(url(job, "/reponses"), json={"saisie_manuelle": SAISIE}, headers=h).status_code == 200
    assert generer(client, h, job).status_code == 200
    return job


def honoraire_range(client, job) -> dict | None:
    return ligne(client, job)["donnees"]["resume"].get("honoraire_calcule")


def test_honoraire_calcule_sur_les_chiffres_saisis(client, tok, h):
    job = dossier_genere(client, tok, h)
    obj = honoraire_range(client, job)
    assert obj["statut"] == "CALCULE" and obj["source"] == "SAISIE" and obj["ca"] == 100_000_000 and (obj["annuel"], obj["mensuel"]) == (1_000_000, 83_333)
    assert obj["titre"] == "Votre offre DC-KNOWING" and set(obj) == CLES_OBJET
    vue = client.get(url(job), headers=h).json()
    assert vue["honoraire_calcule"] == obj


def test_le_chiffre_ecrit_par_le_client_est_retenu_a_dix_pour_cent_pres(client, tok, h):
    job = dossier_genere(client, tok, h, ca_exact=105_000_000)  # écart de 5 % avec les chiffres saisis
    obj = honoraire_range(client, job)
    assert (obj["statut"], obj["source"], obj["ca"], obj["ca_documents"], obj["annuel"]) == ("CALCULE", "DECLARE", 105_000_000, 100_000_000, 1_050_000)


def test_un_ecart_important_n_affiche_aucun_montant_dans_le_rapport(client, tok, h):
    job = dossier_genere(client, tok, h, ca_exact=50_000_000)
    obj = honoraire_range(client, job)
    assert (obj["statut"], obj["motif"], obj["annuel"], obj["ecart_pct"]) == ("A_CALCULER", "ECART", None, 50.0)
    md = client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode()
    assert "sera calculé avec votre collaborateur" in espaces(md) and "Honoraire annuel 2027" not in md and "50 000 000" not in espaces(md)


def test_ancien_client_sans_courrier_titre_charte_et_validation_inchangee(client, tok, h):
    job = ancien_client(client, tok)
    traiter(client, tok, job)
    vue = client.get(url(job), headers=h).json()
    assert vue["statut"] == "A_VALIDER" and vue["honoraire_calcule"]["titre"] == "Votre charte d'honoraires 2027"
    assert vue["honoraire_calcule"]["annuel"] == 1_000_000 and vue["charte"]["statut"] == "NON_TROUVEE"
    assert client.sb.tables["rapports"][0]["statut"] != "envoye"  # toujours en attente d'un conseiller


def test_vue_liste_detail_et_actions_exposent_honoraire_calcule(client, tok, h):
    job = post(client, tok).json()["job_id"]
    assert client.get("/api/admin/diagnostics", headers=h).json()[0]["honoraire_calcule"] is None  # rapport pas encore généré
    assert client.patch(url(job, "/reponses"), json={"saisie_manuelle": SAISIE}, headers=h).status_code == 200
    reponse = generer(client, h, job).json()
    assert reponse["honoraire_calcule"]["annuel"] == 1_000_000
    en_liste = {d["job_id"]: d for d in client.get("/api/admin/diagnostics", headers=h).json()}
    assert en_liste[job]["honoraire_calcule"] == reponse["honoraire_calcule"] == client.get(url(job), headers=h).json()["honoraire_calcule"]
    envoi = client.post(url(job, "/valider-envoi"), headers=h)
    assert envoi.status_code == 200 and envoi.json()["honoraire_calcule"] == reponse["honoraire_calcule"]


def test_rapport_a_regenerer_n_affiche_plus_l_ancien_chiffre(client, tok, h):
    job = dossier_genere(client, tok, h)
    r = corriger(client, h, job, {"ca_exact": 105_000_000})
    assert r.status_code == 200 and completion.REGENERER in r.json()["elements_manquants"]
    assert r.json()["honoraire_calcule"] is None  # le chiffre rangé date d'avant la modification
    assert generer(client, h, job).json()["honoraire_calcule"]["ca"] == 105_000_000  # régénéré : calculé sur le nouveau chiffre


def test_regeneration_ne_garde_pas_un_ancien_honoraire(client, tok, h):
    job = dossier_genere(client, tok, h)
    assert honoraire_range(client, job)["source"] == "SAISIE"
    corriger(client, h, job, {"ca_exact": 98_000_000})
    generer(client, h, job)
    obj = honoraire_range(client, job)
    assert (obj["source"], obj["ca"], obj["annuel"]) == ("DECLARE", 98_000_000, 980_000)
    corriger(client, h, job, {"ca_exact": None})
    generer(client, h, job)
    assert honoraire_range(client, job)["source"] == "SAISIE"


def test_la_fusion_avec_le_planning_conserve_l_honoraire(client, tok):
    """Le résumé est remplacé en bloc à la fin de la génération : le planning s'y ajoute sans faire disparaître l'honoraire."""
    job = post(client, tok, saisie_manuelle=SAISIE, ca_exact=100_000_000).json()["job_id"]
    traiter(client, tok, job)
    resume = ligne(client, job)["donnees"]["resume"]
    assert resume["planning"] > 0 and resume["honoraire_calcule"]["annuel"] == 1_000_000 and resume["honoraire_calcule"]["source"] == "DECLARE"
    assert resume["verdict"] and "points_forts" in resume  # le reste du résumé est intact


def test_sans_planning_l_honoraire_est_quand_meme_range(client, tok, monkeypatch):
    from app import pipeline
    monkeypatch.setattr(pipeline.Pipeline, "_planning", lambda *a, **k: 0)
    job = post(client, tok, saisie_manuelle=SAISIE).json()["job_id"]
    traiter(client, tok, job)
    resume = ligne(client, job)["donnees"]["resume"]
    assert "planning" not in resume and resume["honoraire_calcule"]["annuel"] == 1_000_000


def test_parcours_complet_honoraire_actuel_superieur_au_bareme(client, tok, h):
    """Ancien client à 100 000 F par mois avec 5 M de chiffre d'affaires : le conseiller voit les deux montants, le rapport n'en écrit aucun."""
    job = ancien_client(client, tok, saisie_manuelle={"N": {"CA": 5_000_000, "ACH": 3_000_000}}, ca_exact=5_000_000, honoraire_actuel=MENSUEL_100K)
    traiter(client, tok, job)
    obj = client.get(url(job), headers=h).json()["honoraire_calcule"]
    assert (obj["statut"], obj["motif"], obj["ca"], obj["annuel"], obj["mensuel"]) == ("A_CALCULER", "INFERIEUR_ACTUEL", 5_000_000, None, None)
    assert (obj["calcule_annuel"], obj["actuel_annuel"], obj["actuel_mensuel"]) == (60_000, 1_200_000, 100_000)
    md = espaces(client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode())
    assert "sera confirmé avec votre collaborateur à partir de votre situation actuelle" in md
    for interdit in ("Honoraire annuel 2027", "Honoraire actuel", "Barème", "1 200 000"):
        assert interdit not in md, interdit
    assert "60 000 F" not in pages(md)[4] and "100 000 F" not in pages(md)[4]
    # le conseiller corrige l'honoraire actuel : le chiffre rangé est périmé, puis recalculé à la régénération
    corriger(client, h, job, {"honoraire_actuel": {"montant": 4_000, "periode": "M"}})  # 48 000 par an < 60 000 : le barème l'emporte
    assert client.get(url(job), headers=h).json()["honoraire_calcule"] is None
    assert generer(client, h, job).status_code == 200
    obj = client.get(url(job), headers=h).json()["honoraire_calcule"]
    assert (obj["statut"], obj["annuel"], obj["mensuel"], obj["actuel_annuel"]) == ("CALCULE", 60_000, 5_000, 48_000)


def test_le_visiteur_ne_recoit_jamais_l_objet_calcule_ni_les_montants_du_conseiller(client, tok):
    """L'objet honoraire_calcule (avec le montant du barème et l'honoraire actuel) est réservé aux conseillers : le visiteur n'a que le rapport."""
    job = post(client, tok, saisie_manuelle={"N": {"CA": 5_000_000, "ACH": 3_000_000}}, ca_exact=5_000_000, honoraire_actuel=MENSUEL_100K).json()["job_id"]
    vue = traiter(client, tok, job)
    assert vue["statut"] == "ENVOYE"
    assert ligne(client, job)["donnees"]["resume"]["honoraire_calcule"]["motif"] == "INFERIEUR_ACTUEL"
    for corps in (vue, client.get("/api/me/diagnostics", headers=auth(tok)).json(), client.get(f"/api/diagnostics/{job}/journal", headers=auth(tok)).json()):
        texte = json.dumps(corps)
        for interdit in ("honoraire_calcule", "calcule_annuel", "actuel_annuel", "honoraire_actuel", "ca_exact"):
            assert interdit not in texte, interdit


# ------------------------------------------------------------------ courrier confirmé : rien ne change
def test_courrier_confirme_pas_d_honoraire_calcule_et_page_5_inchangee(client, tok, h):
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    job = pret_a_valider(client, tok, h, ca_exact=125_000_000)
    vue = client.get(url(job), headers=h).json()
    assert vue["charte"]["statut"] == "CONFIRMEE" and vue["honoraire_calcule"] is None
    assert ligne(client, job)["donnees"]["resume"].get("honoraire_calcule") is None
    md = client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode()
    assert "Votre courrier d'honoraires 2027" in md and "Honoraire annuel 2027" not in md and "Votre honoraire 2027" not in md
    assert "1 250 000" not in espaces(md) and "Votre offre DC-KNOWING" not in md and "Votre charte d'honoraires 2027" not in md
    assert client.get("/api/admin/diagnostics", headers=h).json()[0]["honoraire_calcule"] is None
    assert envoyer(client, h, job).json()["honoraire_calcule"] is None


def test_courrier_confirme_page_5_identique_avec_ou_sans_chiffre_exact(settings):
    d, e = donnees(), donnees(ca_exact=125_000_000)
    d["charte"] = e["charte"] = courrier()
    p5, p5_avec = pages(rediger(settings, d)[0])[4], pages(rediger(settings, e)[0])[4]
    assert p5 == p5_avec and "Votre courrier d'honoraires 2027" in p5 and "Honoraire annuel 2027" not in p5
    assert rediger(settings, d)[1]["honoraire_calcule"] is None and "Vos honoraires 2027" in rediger(settings, d)[0]  # page 1 : puce du courrier gardée


def test_la_mention_des_cases_du_courrier_est_celle_du_courrier(settings):
    d = donnees()
    d["charte"] = courrier(coupon=COUPON_COURT)
    assert "cases: J'accepte la proposition d'honoraires ci-dessus | Je souhaite un entretien avant de répondre" in pages(rediger(settings, d)[0])[4]


# ------------------------------------------------------------------ colonne « Charte » (liste CSV)
def csv_corps(client, h):
    r = client.get("/api/admin/diagnostics.csv", headers=h)
    assert r.status_code == 200
    lignes = list(csv.reader(io.StringIO(r.text.lstrip("﻿")), delimiter=";"))
    return lignes[0], {row[0]: row for row in lignes[1:]}


def test_csv_charte_calculee_etablie_et_vide(client, tok, h):
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    etabli = pret_a_valider(client, tok, h)
    envoyer(client, h, etabli)
    calcule = dossier_genere(client, client.sb.add_user("calcule@exemple.ci"), h)
    pas_genere = post(client, client.sb.add_user("vide@exemple.ci")).json()["job_id"]
    entete, corps = csv_corps(client, h)
    assert entete[-2:] == ["Charte", "Réponse"]
    assert corps[ligne(client, etabli)["reference"]][-2] == "établie"
    assert corps[ligne(client, calcule)["reference"]][-2] == "calculée"
    assert corps[ligne(client, pas_genere)["reference"]][-2] == ""


# ------------------------------------------------------------------ page 5 du rapport (Markdown balisé)
def carte(settings, compact=0, avec_ratios=True, **formulaire):
    d = donnees(**formulaire)
    return pages(rediger(settings, d, compact, avec_ratios)[0])[4], d


def test_page_5_calculee_ancien_client(settings):
    p5, _ = carte(settings)
    p5 = espaces(p5)
    for attendu in ("etiquette: Votre honoraire 2027", "titre: Votre charte d'honoraires 2027", "ligne: Chiffre d'affaires retenu | 125 000 000 F CFA",
                    "petit: Chiffre d'affaires lu dans vos documents.", "petit: Barème : 1 % du chiffre d'affaires, minimum 60 000 F CFA par an.",
                    "ligne: Honoraire annuel 2027 | 1 250 000 F CFA", "ligne: soit par mois | 104 167 F CFA",
                    "ligne: Socle des applications | 10 000 F CFA par mois", "total: Total mensuel 2027 | 114 167 F CFA",
                    "note: Aperçu à confirmer avec votre collaborateur lors de l'entretien.", "etiquette: Vos deux documents",
                    "**1.** Ce dossier de mesures", "**2.** Votre planning 2027, avec le minimum à payer", "```decision"):
        assert attendu in p5, attendu
    assert "Le minimum annuel s'applique" not in p5 and "proposition d'honoraires 2027" not in p5 and "Vos trois documents" not in p5


def test_page_5_calculee_minimum_applique(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 4_000_000
    p5 = espaces(pages(rediger(settings, d)[0])[4])
    assert "ligne: Chiffre d'affaires retenu | 4 000 000 F CFA" in p5 and "ligne: Honoraire annuel 2027 | 60 000 F CFA" in p5
    assert "total: Total mensuel 2027 | 15 000 F CFA" in p5
    assert "ligne: soit par mois | 5 000 F CFA" in p5 and "Le minimum annuel s'applique à votre chiffre d'affaires." in p5


def test_page_5_prospect_avec_chiffre_ecrit(settings):
    p5, _ = carte(settings, type_client="PROSPECT", ca_exact=125_000_000)
    p5 = espaces(p5)
    assert "etiquette: Aperçu" in p5 and "titre: Votre offre DC-KNOWING" in p5 and "petit: Chiffre d'affaires que vous avez indiqué." in p5
    assert "ligne: Honoraire annuel 2027 | 1 250 000 F CFA" in p5 and "Votre charte d'honoraires" not in p5 and "votre courrier" not in p5.lower()


def test_page_5_chiffres_saisis(settings):
    d = donnees(mode_donnees="saisie")
    assert "petit: Chiffre d'affaires tiré de vos chiffres saisis." in espaces(pages(rediger(settings, d)[0])[4])


def test_page_5_sur_devis(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 250_000_000
    p5 = espaces(pages(rediger(settings, d)[0])[4])
    assert "texte: Au-delà de 200 M F CFA de chiffre d'affaires, vos honoraires sont établis sur devis par votre collaborateur." in p5
    assert "Honoraire annuel 2027" not in p5 and "soit par mois" not in p5 and "250 000 000" not in p5
    assert "etiquette: Vos deux documents" in p5 and "```decision" in p5


def test_page_5_a_calculer_chiffre_absent(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"] = {"valeur": "NON_DISPONIBLE", "confiance": 0.0}
    md, resume = rediger(settings, d)
    p5 = espaces(pages(md)[4])
    assert "texte: Votre honoraire 2027 sera calculé avec votre collaborateur à partir de votre chiffre d'affaires exact." in p5
    assert "diffère" not in p5 and "Honoraire annuel 2027" not in p5
    assert (resume["honoraire_calcule"]["statut"], resume["honoraire_calcule"]["motif"]) == ("A_CALCULER", "ABSENT")


def test_page_5_a_calculer_ecart(settings):
    d = donnees(type_client="PROSPECT", ca_exact=50_000_000)
    md, resume = rediger(settings, d)
    p5 = espaces(pages(md)[4])
    assert "sera calculé avec votre collaborateur à partir de votre chiffre d'affaires exact. Le chiffre d'affaires indiqué diffère de celui de vos documents." in p5
    assert "50 000 000" not in p5 and "125 000 000" not in p5 and "Honoraire annuel 2027" not in p5
    assert resume["honoraire_calcule"]["motif"] == "ECART" and resume["honoraire_calcule"]["ecart_pct"] == 60.0


def test_page_5_a_calculer_ecart_ecrit_l_honoraire_actuel(settings):
    """Ancien client dont le chiffre d'affaires saisi diverge des documents : pas de montant calculé, mais l'honoraire qu'il a indiqué reste écrit."""
    d = donnees(ca_exact=12_500_000, honoraire_actuel={"montant": 5_000, "periode": "M"})  # 12,5 M saisis, 125 M dans les documents
    md, resume = rediger(settings, d)
    p5 = espaces(pages(md)[4])
    assert resume["honoraire_calcule"]["motif"] == "ECART" and resume["honoraire_calcule"]["actuel_mensuel"] == 5_000
    assert "Le chiffre d'affaires indiqué diffère de celui de vos documents." in p5 and "ligne: Honoraire actuel | 5 000 F CFA par mois" in p5
    assert "Honoraire annuel 2027" not in p5 and "Socle des applications" not in p5


def test_page_5_le_chiffre_ecrit_est_retenu_dans_la_tolerance(settings):
    p5, _ = carte(settings, ca_exact=130_000_000)  # 4 % d'écart avec les 125 M des documents
    assert "ligne: Chiffre d'affaires retenu | 130 000 000 F CFA" in espaces(p5) and "ligne: Honoraire annuel 2027 | 1 300 000 F CFA" in espaces(p5)


def test_page_5_calculee_avec_honoraire_actuel_par_mois_et_par_an(settings):
    mois = espaces(pages(rediger(settings, donnees(honoraire_actuel=MENSUEL_100K))[0])[4])
    assert "ligne: Honoraire actuel | 100 000 F CFA par mois" in mois and "ligne: Honoraire annuel 2027 | 1 250 000 F CFA" in mois
    assert mois.index("Honoraire actuel") < mois.index("Honoraire annuel 2027")
    an = espaces(pages(rediger(settings, donnees(honoraire_actuel={"montant": 1_200_000, "periode": "A"}))[0])[4])
    assert "ligne: Honoraire actuel | 1 200 000 F CFA par an" in an
    sans = espaces(pages(rediger(settings, donnees())[0])[4])
    assert "Honoraire actuel" not in sans


def test_page_5_honoraire_actuel_superieur_au_bareme_n_ecrit_aucun_montant(settings):
    d = donnees(honoraire_actuel=MENSUEL_100K, ca_exact=125_000_000)
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 125_000_000
    d["formulaire"]["honoraire_actuel"] = {"montant": 2_000_000, "periode": "A"}  # barème : 1 250 000 < 2 000 000
    md, resume = rediger(settings, d)
    p5 = espaces(pages(md)[4])
    assert "texte: Votre honoraire 2027 sera confirmé avec votre collaborateur à partir de votre situation actuelle." in p5
    for interdit in ("Honoraire annuel 2027", "Honoraire actuel", "soit par mois", "Barème", "2 000 000", "1 250 000", "104 167", "calculé avec votre collaborateur"):
        assert interdit not in p5, interdit
    h = resume["honoraire_calcule"]
    assert (h["statut"], h["motif"], h["annuel"], h["calcule_annuel"], h["actuel_annuel"], h["actuel_mensuel"]) == (
        "A_CALCULER", "INFERIEUR_ACTUEL", None, 1_250_000, 2_000_000, 166_667)
    assert "etiquette: Vos deux documents" in p5 and "```decision" in p5 and "Votre collaborateur vous attend" in p5


def test_page_5_cas_du_client_qui_paie_100_000_par_mois_avec_5_millions_de_chiffre_d_affaires(settings):
    d = donnees(honoraire_actuel=MENSUEL_100K, ca_exact=5_000_000)
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 5_000_000
    p5 = espaces(pages(rediger(settings, d)[0])[4])
    assert "sera confirmé avec votre collaborateur à partir de votre situation actuelle" in p5 and "60 000" not in p5 and "100 000" not in p5


def test_les_autres_motifs_passent_avant_l_honoraire_actuel_dans_le_rapport(settings):
    enorme = {"montant": 50_000_000_000, "periode": "A"}
    d = donnees(honoraire_actuel=enorme)
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 250_000_000
    assert "établis sur devis par votre collaborateur" in espaces(pages(rediger(settings, d)[0])[4])
    ecart = pages(rediger(settings, donnees(honoraire_actuel=enorme, ca_exact=50_000_000))[0])[4]
    assert "diffère de celui de vos documents" in ecart and "situation actuelle" not in ecart


def test_courrier_confirme_ignore_l_honoraire_actuel(settings):
    d, e = donnees(), donnees(honoraire_actuel=MENSUEL_100K, ca_exact=5_000_000)
    d["charte"] = e["charte"] = courrier()
    assert pages(rediger(settings, d)[0])[4] == pages(rediger(settings, e)[0])[4]
    assert "Honoraire actuel" not in pages(rediger(settings, e)[0])[4] and rediger(settings, e)[1]["honoraire_calcule"] is None


@pytest.mark.parametrize("compact", [0, 1, 2])
def test_page_5_reste_balisee_a_chaque_niveau_compact(settings, compact):
    for cas in ("normal", "minimum", "sur_devis", "absent", "ecart"):
        d = donnees(**({"ca_exact": 50_000_000} if cas == "ecart" else {}))
        cr = d["ia"]["compte_resultat"]["chiffre_affaires_ht"]
        if cas == "minimum":
            cr["valeur"] = 4_000_000
        elif cas == "sur_devis":
            cr["valeur"] = 250_000_000
        elif cas == "absent":
            d["ia"]["compte_resultat"]["chiffre_affaires_ht"] = {"valeur": "NON_DISPONIBLE", "confiance": 0.0}
        md, _ = rediger(settings, d, compact)
        assert len(pages(md)) == 6 and "```cartes" in pages(md)[4] and "```decision" in pages(md)[4], (cas, compact)  # six pages balisées
        assert "Votre collaborateur vous attend" in pages(md)[4]


def test_le_niveau_compact_ne_retire_que_les_lignes_d_appoint(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 4_000_000
    p0, p1, p2 = (espaces(pages(rediger(settings, d, n)[0])[4]) for n in (0, 1, 2))
    assert "Le minimum annuel s'applique" in p0 and "Le minimum annuel s'applique" not in p1 and "petit: Chiffre d'affaires lu dans vos documents." in p1
    assert "petit: Chiffre d'affaires lu dans vos documents." not in p2
    for p in (p0, p1, p2):  # les montants et le barème restent à tous les niveaux
        assert "ligne: Honoraire annuel 2027 | 60 000 F CFA" in p and "total: Total mensuel 2027 | 15 000 F CFA" in p and "ligne: soit par mois | 5 000 F CFA" in p and "petit: Barème : 1 %" in p


def test_page_1_ne_promet_plus_un_document_d_honoraires(settings):
    md = rediger(settings, donnees())[0]
    assert "Vos honoraires 2027" not in md and "Votre planning 2027" in md


def test_resume_du_rapport_porte_l_honoraire(settings):
    resume = rediger(settings, donnees())[1]
    assert resume["honoraire_calcule"]["annuel"] == 1_250_000 and set(resume["honoraire_calcule"]) == CLES_OBJET


def test_rapport_sans_analyse_des_ratios_calcule_quand_meme(settings):
    """Si l'analyse des ratios a échoué en amont, la page 5 est tout de même établie (le chiffre d'affaires vient des données lues)."""
    md, resume = rediger(settings, donnees(ca_exact=120_000_000), avec_ratios=False)
    assert resume["honoraire_calcule"]["ca"] == 120_000_000 and "ligne: Honoraire annuel 2027 | 1 200 000 F CFA" in espaces(pages(md)[4])


# ------------------------------------------------------------------ lecture du chiffre d'affaires dans le bilan (IA simulée)
def ia_avec_ca(valeur, confiance=0.95) -> dict:
    ia = copy.deepcopy(EXEMPLE["ia"])
    ia["compte_resultat"]["chiffre_affaires_ht"] = {"valeur": valeur, "confiance": confiance, "sources": "ligne Chiffre d'affaires"}
    return ia


def test_la_consigne_demande_la_ligne_chiffre_d_affaires_du_compte_de_resultat():
    prompt = extraction.SYSTEM_PROMPT
    ligne_ca = next(p for p in prompt.splitlines() if p.startswith("chiffre_affaires_ht"))
    for attendu in ("ligne « Chiffre d'affaires » du compte de résultat", "ventes de marchandises", "produits fabriqués", "travaux et services vendus",
                    "produits accessoires", "subventions d'exploitation", "autres produits", "produits financiers", "exercice N", "hors TVA",
                    "chiffre_affaires_n1", "Balance : comptes 70"):
        assert attendu in ligne_ca, attendu
    assert "Tu ne calcules jamais" in prompt  # l'IA lit, elle n'additionne pas ce que le document ne donne pas... sauf les quatre postes ci-dessus


def test_les_lignes_du_chiffre_d_affaires_survivent_a_la_troncature_d_une_liasse():
    """Une liasse a des annexes très longues : la ligne « Chiffre d'affaires » ne doit pas être coupée avant d'arriver à l'IA."""
    en_tete = ["ETATS FINANCIERS SYSTEME NORMAL", "Exercice clos le 31/12/2025", "", "", ""]
    annexes = [f"Note annexe {i} | detail numero {i} | {i * 1000} | commentaire de remplissage" for i in range(3000)]
    compte = ["COMPTE DE RESULTAT", "Ventes de marchandises (TA) | 100000000 | 95000000", "Ventes de produits fabriqués (TB) | 20000000 | 15000000",
              "Travaux et services vendus (TC) | 3000000 | 2000000", "Produits accessoires (TD) | 2000000 | 1000000",
              "CHIFFRE D'AFFAIRES (TA+TB+TC+TD) (XB) | 125000000 | 118000000"]
    texte = "\n".join(en_tete + annexes + compte)
    assert len(texte) > 60_000
    coupe = fit_budget(texte, 60_000)
    assert len(coupe) <= 60_100 and "tronqué" in coupe
    for ligne_ca in compte[1:]:
        assert ligne_ca in coupe
    assert fit_budget("compte | solde\n701 | 5", 60_000) == "compte | solde\n701 | 5"  # un texte court n'est pas touché


LIASSE = b"ETATS FINANCIERS\nCHIFFRE D'AFFAIRES (XB);125000000;118000000\nSubventions d'exploitation (TE);500000;0\n"


def deposer_liasse(client, tok, **over) -> str:
    """Dépôt d'un ancien client avec une liasse que le serveur ne sait pas totaliser (ce n'est pas une balance) : la lecture est celle de l'IA."""
    docs = [{"id": deposer_fichier(client.sb, tok, "liasse.csv", LIASSE), "type": "balance"}]
    corps = {**FORM, "documents": docs, "type_client": "ACTUEL", "raison_sociale": "Société Exemple SARL", **over}
    r = client.post("/api/diagnostics", json=corps, headers=auth(tok))
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def test_ia_lit_le_chiffre_d_affaires_de_la_liasse_et_l_honoraire_en_decoule(client, tok, h):
    client.llm.payload = ia_avec_ca(125_000_000)
    job = deposer_liasse(client, tok)
    traiter(client, tok, job)
    assert "CHIFFRE D'AFFAIRES (XB)" in client.llm.prompts[0]  # la ligne est bien transmise à l'IA
    obj = client.get(url(job), headers=h).json()["honoraire_calcule"]
    assert (obj["statut"], obj["source"], obj["ca"], obj["annuel"], obj["mensuel"]) == ("CALCULE", "DOCUMENTS", 125_000_000, 1_250_000, 104_167)
    assert obj["titre"] == "Votre charte d'honoraires 2027"


@pytest.mark.parametrize("valeur,confiance", [("NON_DISPONIBLE", 0.0), (125_000_000, 0.4)])
def test_chiffre_d_affaires_introuvable_ou_peu_sur_donne_a_calculer(client, tok, h, valeur, confiance):
    """Non lu, ou lu avec une confiance inférieure à 0,60 : aucun montant n'est inventé, le collaborateur calcule avec le client."""
    client.llm.payload = ia_avec_ca(valeur, confiance)
    job = deposer_liasse(client, tok)
    traiter(client, tok, job)
    obj = client.get(url(job), headers=h).json()["honoraire_calcule"]
    assert (obj["statut"], obj["motif"], obj["ca"], obj["annuel"], obj["ca_documents"]) == ("A_CALCULER", "ABSENT", None, None, None)
    md = client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode()
    assert "sera calculé avec votre collaborateur" in espaces(md) and "Honoraire annuel 2027" not in md


def test_chiffre_d_affaires_introuvable_mais_ecrit_par_le_client(client, tok, h):
    client.llm.payload = ia_avec_ca("NON_DISPONIBLE", 0.0)
    job = deposer_liasse(client, tok, ca_exact="125 000 000")
    traiter(client, tok, job)
    obj = client.get(url(job), headers=h).json()["honoraire_calcule"]
    assert (obj["statut"], obj["source"], obj["ca"], obj["annuel"], obj["ca_documents"]) == ("CALCULE", "DECLARE", 125_000_000, 1_250_000, None)


def test_chiffre_d_affaires_de_la_balance_calcule_par_le_serveur_prime_sur_l_ia(client, tok):
    client.llm.payload = ia_avec_ca(1_000)  # lecture fausse de l'IA
    balance = b"compte;libelle;debit;credit\n701;Ventes;0;125000000\n707;Services;0;5000000\n601;Achats;82000000;0\n"
    docs = [{"id": deposer_fichier(client.sb, tok, "balance.csv", balance), "type": "balance"}]
    job = client.post("/api/diagnostics", json={**FORM, "documents": docs}, headers=auth(tok)).json()["job_id"]
    traiter(client, tok, job)
    assert ligne(client, job)["donnees"]["resume"]["honoraire_calcule"]["ca"] == 130_000_000  # comptes 701 + 707, totalisés par le serveur


def liasse_excel(tmp_path):
    """Liasse Excel fictive : bilan, compte de résultat (avec sa colonne LIBELLES) et une annexe. Renvoie le chemin du classeur."""
    from openpyxl import Workbook
    wb = Workbook()
    actif = wb.active
    actif.title = "Bilan Actif"
    actif.append(["REF", "ACTIF", "EXERCICE N", "EXERCICE N-1"])
    actif.append(["AZ", "Total actif immobilise", 35_000_000, 30_000_000])
    resultat = wb.create_sheet("Compte de resultat")
    resultat.append(["REF", "LIBELLES", "NOTE", "EXERCICE N", "EXERCICE N-1"])
    resultat.append(["TA", "Ventes de marchandises", "21", 100_000_000, 95_000_000])
    resultat.append(["TB", "Ventes de produits fabriqués", "21", 20_000_000, 15_000_000])
    resultat.append(["XB", "CHIFFRE D'AFFAIRES (TA+TB+TC+TD)", None, 125_000_000, 118_000_000])
    resultat.append(["TE", "Subventions d'exploitation", None, 500_000, 0])
    resultat.append(["ZZ", "Vente à Monsieur Dupont Kouame", None, 1_000, 0])  # un libellé qui porte un nom : reste masqué
    annexe = wb.create_sheet("Note 21")
    annexe.append(["Designation", "Exercice N", "Exercice N-1"])
    annexe.append(["Ventes de marchandises", 100_000_000, 95_000_000])
    fichier = tmp_path / "Etats financiers 2025.xlsx"
    wb.save(fichier)
    return fichier


def test_liasse_excel_n_est_pas_additionnee_a_tort_par_le_serveur(tmp_path):
    """Une liasse Excel (bilan, compte de résultat, annexes) n'est pas une balance : le serveur ne calcule aucun chiffre d'affaires dessus,
    ce qui laisse la lecture à l'IA (qui a la ligne « Chiffre d'affaires »). Un faux total tiré d'une annexe serait pire qu'aucun."""
    fichier = liasse_excel(tmp_path)
    assert comprehension.comprendre([(fichier.name, fichier)]).faits == {}  # rien de calculé par le serveur : la liasse part telle quelle à l'IA


def test_les_rubriques_du_chiffre_d_affaires_restent_lisibles_pour_l_ia(tmp_path):
    """La pseudonymisation masquait toute la colonne LIBELLES d'un compte de résultat Excel : l'IA ne voyait plus que des chiffres.
    Les rubriques du chiffre d'affaires restent lisibles ; un libellé qui porte un nom reste masqué."""
    from app.pseudonymise import Pseudonymes, pseudonymiser_tableaux
    fichier = liasse_excel(tmp_path)
    texte = pseudonymiser_tableaux(fichier, fichier.name, Pseudonymes())
    for lisible in ("XB | CHIFFRE D'AFFAIRES (TA+TB+TC+TD) |  | 125000000 | 118000000", "TA | Ventes de marchandises | 21 | 100000000 | 95000000",
                    "Ventes de produits fabriqués", "Subventions d'exploitation"):
        assert lisible in texte, lisible
    assert "Dupont" not in texte and "Kouame" not in texte and "ZZ | [LIBELLÉ]" in texte
    sans_en_tete = tmp_path / "sans_en_tete.csv"
    sans_en_tete.write_text("ETATS FINANCIERS DE LA SOCIETE EXEMPLE\nChiffre d'affaires;125000000;118000000\nVente a Monsieur Dupont;1000;0\n", encoding="utf-8")
    texte = pseudonymiser_tableaux(sans_en_tete, sans_en_tete.name, Pseudonymes())
    assert "Chiffre d'affaires | 125000000 | 118000000" in texte and "Dupont" not in texte and "EXEMPLE" not in texte


# ------------------------------------------------------------------ garde-fous du dépôt
def test_aucun_montant_de_frais_dans_le_rapport_calcule(settings):
    md = espaces(rediger(settings, donnees())[0])
    assert "frais d'entrée" not in md.lower() and "hors honoraires" not in md.lower()
    # seul le socle des applications (10 000 F par mois) s'ajoute à l'honoraire calculé (demande du 17 décembre 2026)
    assert md.count("10 000 F CFA") == 1 and "ligne: Socle des applications | 10 000 F CFA par mois" in md


def test_le_schema_expose_la_borne_du_formulaire():
    assert schemas.MONTANT_MAX == 10_000_000_000_000 and "ca_exact" in DepotForm.model_fields
