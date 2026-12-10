"""Proforma des déclarations 2027 (réunion du 10 décembre) : TEE, DME, IBIC et patente, avec les chiffres du client remplis.
Tous les taux viennent de parametres_budget.json ; ceux que le cabinet n'a pas confirmés portent une étoile et l'impôt sur les bénéfices du réel
n'est pas chiffré (son taux ne figure pas dans les données du cabinet)."""
import re

import pytest
from app import budget_obligations as B
from app import planning_document, redaction_360, report
from test_rapport_6_pages import donnees
from test_rapport_6_pages import rediger as rediger_rapport

PROFIL = {"ca": 38_000_000, "regime": "TEE", "adherent_cga": False, "commerce": True, "effectif": 0, "masse_salariale": 0, "tva_exoneree": False}


def ligne(b: dict, code: str) -> dict:
    return next(x for x in b["proforma"] if x["code"] == code)


# ------------------------------------------------------------------ calcul
def test_tee_commerce_quatre_pour_cent_et_moitie_avec_le_centre():
    r = ligne(B.estimer(PROFIL), "tee")
    assert r["declaration"] == "Déclaration TEE" and r["base"] == 38_000_000 and r["taux"] == 0.04
    assert r["impot"] == 1_520_000 and r["avec_cga"] == 760_000 and not r["deja_cga"] and not r["a_confirmer"]


def test_tee_services_cinq_pour_cent():
    r = ligne(B.estimer({**PROFIL, "commerce": False}), "tee")
    assert r["taux"] == 0.05 and r["impot"] == 1_900_000 and r["avec_cga"] == 950_000


def test_tee_adherent_du_centre_la_reduction_est_deja_appliquee():
    b = B.estimer({**PROFIL, "adherent_cga": True})
    r = ligne(b, "tee")
    assert r["impot"] == r["avec_cga"] == 760_000 and r["deja_cga"]
    assert b["total"] == 760_000  # la proforma redit le budget, elle ne s'y ajoute pas


def test_rme_taux_du_cabinet_signale_a_confirmer():
    prospect = ligne(B.estimer({**PROFIL, "regime": "RME", "ca": 60_000_000}), "rme")
    assert prospect["declaration"] == "Déclaration DME" and prospect["taux"] == 0.06 and prospect["impot"] == 3_600_000 and prospect["avec_cga"] == 2_400_000
    assert prospect["a_confirmer"] is True  # sources contradictoires à la réunion : 6 % / 4 % ou 7 % / 5 %
    adherent = ligne(B.estimer({**PROFIL, "regime": "RME", "ca": 60_000_000, "adherent_cga": True}), "rme")
    assert adherent["taux"] == 0.04 and adherent["impot"] == 2_400_000 and adherent["deja_cga"]


def test_reel_ibic_non_chiffre_et_patente_du_budget():
    b = B.estimer({**PROFIL, "regime": "REEL_SIMPLIFIE", "ca": 125_000_000, "resultat": 20_400_000, "effectif": 15, "masse_salariale": 30_000_000})
    assert [x["code"] for x in b["proforma"]] == ["ibic", "patente"]
    ibic, patente = ligne(b, "ibic"), ligne(b, "patente")
    assert ibic["base"] == 20_400_000 and ibic["taux"] is None and ibic["impot"] is None and ibic["a_confirmer"] is True  # aucun taux inventé
    assert patente["impot"] == next(x["montant"] for x in b["lignes"] if x["code"] == "patente") and patente["base"] == 125_000_000


@pytest.mark.parametrize("regime", ["TEE", "RME"])
def test_pas_de_proforma_sans_chiffre_d_affaires(regime):
    assert B.estimer({**PROFIL, "regime": regime, "ca": None})["proforma"] == []


def test_les_taux_non_confirmes_sont_dans_les_parametres():
    p = B.parametres()
    assert p["rme"]["a_confirmer"] is True and p["ibic"]["taux"] is None and p["ibic"]["a_confirmer"] is True


# ------------------------------------------------------------------ texte
def test_bloc_tee_remplit_les_chiffres_sans_etoile():
    md = "\n".join(redaction_360.bloc_proforma(B.estimer(PROFIL)))
    assert "Votre déclaration 2027 · proforma préremplie" in md and "| Déclaration TEE | Chiffre d'affaires : 38 M F | 4 % | 1 520 000 F | 760 000 F |" in md
    assert "*" not in md  # tous les chiffres sont confirmés


def test_bloc_rme_marque_le_taux_a_confirmer():
    md = "\n".join(redaction_360.bloc_proforma(B.estimer({**PROFIL, "regime": "RME", "ca": 60_000_000})))
    assert "| Déclaration DME | Chiffre d'affaires : 60 M F | 6 % * |" in md and "* À confirmer" in md


def test_bloc_reel_n_invente_aucun_taux_d_ibic():
    md = redaction_360.bloc_proforma(B.estimer({**PROFIL, "regime": "REEL_SIMPLIFIE", "ca": 125_000_000, "resultat": 20_400_000, "effectif": 5}))
    ibic = next(x for x in md if x.startswith("| Déclaration IBIC"))
    assert "Résultat de l'exercice : 20,4 M F" in ibic and ibic.count("à confirmer *") == 2 and not re.search(r"\d\s*%", ibic)
    assert any(x.startswith("| Patente et valeur locative") for x in md)


def test_bloc_adherent_dit_deja_applique():
    md = "\n".join(redaction_360.bloc_proforma(B.estimer({**PROFIL, "adherent_cga": True})))
    assert "déjà appliqué" in md and "760 000 F" in md


def test_bloc_vide_quand_il_n_y_a_rien_a_declarer():
    assert redaction_360.bloc_proforma(B.estimer({**PROFIL, "ca": None})) == []


# ------------------------------------------------------------------ rapport et planning
def avec_regime(regime: str, effectif: int, ca: int | None = None, **formulaire) -> dict:
    d = donnees(**formulaire)
    d["entreprise"]["effectif"] = effectif
    d["formulaire"]["regime_fiscal_declare"] = regime
    if ca:
        d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = ca
    return d


def test_la_page_3_du_rapport_porte_la_proforma_avant_le_budget(settings):
    md, _ = rediger_rapport(settings, avec_regime("TEE", 0, ca=38_000_000, type_client="PROSPECT"))
    page3 = md.split("===PAGE===")[2]
    assert "Votre déclaration 2027 · proforma préremplie" in page3 and "| Déclaration TEE |" in page3
    assert page3.index("proforma préremplie") < page3.index("Votre budget minimum 2027 selon les textes")


def test_la_page_3_du_reel_nomme_l_ibic_et_la_patente(settings):
    md, _ = rediger_rapport(settings, avec_regime("REEL_SIMPLIFIE", 15))
    page3 = md.split("===PAGE===")[2]
    assert "| Déclaration IBIC |" in page3 and "| Patente et valeur locative |" in page3 and "| Déclaration TEE |" not in page3


def test_le_planning_remis_au_client_porte_aussi_la_proforma(settings):
    _, M = report._load_engine(settings)
    plan = planning_document.construire(avec_regime("RME", 3, ca=60_000_000), M)
    assert "proforma préremplie" in plan.md and "| Déclaration DME |" in plan.md
