"""Détail du BFR : stocks + créances − fournisseurs − dettes fiscales − dettes sociales − dettes d'associés − autres dettes, puis la trésorerie nette.
Le détail vient de la balance (comptes 44 ; 42 et 43 ; 46 ; 45, 47 et 48) ou de la saisie du visiteur ; un document lu par l'IA n'a qu'une ligne
« dettes fiscales et sociales »."""
import copy
import json

import pytest
from app import analyse_ratios, comprehension, report, saisie
from app.extraction import completer
from app.schemas import POSTES_SAISIE, DepotForm, IAOutput
from test_rapport_6_pages import donnees
from test_rapport_6_pages import rediger as rediger_rapport

POSTES = {"ca": 100_000_000, "achats": 60_000_000, "stocks": 10_000_000, "creances_clients": 20_000_000, "autres_creances": 5_000_000,
          "dettes_fournisseurs": 8_000_000, "tresorerie_actif": 6_000_000, "tresorerie_passif": 2_000_000, "capitaux_propres": 30_000_000,
          "dettes_financieres": 10_000_000}
DETAIL = {"dettes_fiscales": 3_000_000, "dettes_sociales": 2_000_000, "dettes_associes": 4_000_000, "autres_dettes": 1_000_000}


def lignes(a) -> dict:
    return {ligne["cle"]: ligne["montant"] for ligne in a.bfr_detail}


# ------------------------------------------------------------------ moteur
def test_bfr_detaille_ligne_par_ligne():
    a = analyse_ratios.analyser({**POSTES, **DETAIL})
    assert a.bfr == 10_000_000 + 25_000_000 - 8_000_000 - 3_000_000 - 2_000_000 - 4_000_000 - 1_000_000 == 17_000_000
    assert [ligne["cle"] for ligne in a.bfr_detail] == ["stocks", "creances", "fournisseurs", "fiscales", "sociales", "associes", "autres"]
    assert [ligne["signe"] for ligne in a.bfr_detail] == ["+", "+", "-", "-", "-", "-", "-"]
    assert lignes(a) == {"stocks": 10_000_000, "creances": 25_000_000, "fournisseurs": 8_000_000, "fiscales": 3_000_000, "sociales": 2_000_000,
                         "associes": 4_000_000, "autres": 1_000_000}
    assert a.tresorerie_nette == 4_000_000
    assert sum(ligne["montant"] * (1 if ligne["signe"] == "+" else -1) for ligne in a.bfr_detail) == a.bfr  # les lignes s'additionnent au BFR


def test_sans_detail_une_seule_ligne_fiscale_et_sociale_comme_avant():
    a = analyse_ratios.analyser({**POSTES, "dettes_fiscales_sociales": 5_000_000})
    assert a.bfr == 35_000_000 - 8_000_000 - 5_000_000 == 22_000_000
    assert [ligne["cle"] for ligne in a.bfr_detail] == ["stocks", "creances", "fournisseurs", "fiscales_sociales", "associes", "autres"]
    assert lignes(a)["associes"] == 0 and lignes(a)["autres"] == 0


def test_le_detail_l_emporte_sur_la_ligne_unique_et_les_deux_concordent():
    seul = analyse_ratios.analyser({**POSTES, "dettes_fiscales_sociales": 5_000_000, "dettes_associes": 4_000_000, "autres_dettes": 1_000_000})
    detaille = analyse_ratios.analyser({**POSTES, **DETAIL, "dettes_fiscales_sociales": 5_000_000})
    assert seul.bfr == detaille.bfr == 17_000_000


def test_bfr_non_calculable_sans_stocks_ni_creances():
    sans = {k: v for k, v in POSTES.items() if k != "stocks"}
    a = analyse_ratios.analyser({**sans, **DETAIL})
    assert a.bfr is None and a.bfr_detail is None


def test_liquidite_et_autonomie_gardent_leur_definition():
    """Seul le BFR est détaillé : les ratios de liquidité et d'autonomie ne changent pas quand des dettes d'associés apparaissent."""
    base = {**POSTES, "dettes_fiscales_sociales": 5_000_000}
    avec = {**base, "dettes_associes": 4_000_000, "autres_dettes": 1_000_000}
    ref = json.loads(analyse_ratios.REFERENTIEL.read_text(encoding="utf-8"))
    v0, _ = analyse_ratios.valeurs(base, ref)
    v1, _ = analyse_ratios.valeurs(avec, ref)
    assert v0["bceao_liquidite_generale"] == v1["bceao_liquidite_generale"] and v0["bceao_autonomie_financiere"] == v1["bceao_autonomie_financiere"]
    assert v1["bfr_jours"] < v0["bfr_jours"]  # le BFR, lui, baisse des dettes d'associés et des autres dettes


# ------------------------------------------------------------------ saisie du visiteur
def form() -> DepotForm:
    return DepotForm(raison_sociale="Société X", secteur="Commerce et distribution", effectif=3, contact_nom="Awa K", contact_email="a@b.ci",
                     contact_telephone="0767131993", type_client="ACTUEL", jour_evenement="2026-12-16", consentement=True)


def test_les_nouveaux_postes_sont_acceptes_par_le_schema():
    assert {"FIS", "SOC", "ASS", "AUD"} <= set(POSTES_SAISIE)


def test_saisie_range_le_detail_et_la_somme_fiscale_et_sociale():
    ia = saisie._ia_vide(form())
    poses, _ = saisie.appliquer(ia, {"N": {"STK": 10, "FIS": 3, "SOC": 2, "ASS": 4, "AUD": 1}})
    d = ia["bilan"]["detail"]
    assert (d["dettes_fiscales"]["valeur"], d["dettes_sociales"]["valeur"], d["dettes_associes"]["valeur"], d["autres_dettes"]["valeur"]) == (3, 2, 4, 1)
    assert ia["bilan"]["passif"]["dettes_fiscales_sociales"]["valeur"] == 5  # fiscales + sociales : le moteur et la couverture l'utilisent encore
    assert "dettes_fiscales_sociales" in poses


def test_saisie_avec_les_seules_dettes_fiscales():
    ia = saisie._ia_vide(form())
    saisie.appliquer(ia, {"N": {"FIS": 3}})
    assert ia["bilan"]["passif"]["dettes_fiscales_sociales"]["valeur"] == 3 and "dettes_sociales" not in ia["bilan"]["detail"]


def test_controle_du_bilan_compte_les_nouvelles_dettes():
    juste = {"N": {"IMM": 20, "STK": 8, "CLI": 12, "TRA": 10, "CAP": 25, "EMP": 10, "FOU": 8, "FIS": 2, "DEC": 3, "SOC": 1, "ASS": 1}}
    assert saisie.controle_bilan(juste) is None  # actif 50, passif 50
    sans = {"N": {k: v for k, v in juste["N"].items() if k not in ("SOC", "ASS")}}
    assert saisie.controle_bilan(sans) is None  # actif 50, passif 48 : 4 % d'écart, sous le seuil de 10 %
    assert saisie.controle_bilan({"N": {**juste["N"], "AUD": 10}}) is not None  # passif 60 : 20 % d'écart, les autres dettes comptent


def test_la_saisie_complete_donne_un_bfr_detaille_de_bout_en_bout(settings):
    s = {"N": {"CA": 100, "ACH": 60, "PER": 10, "AUT": 10, "DOT": 2, "FIN": 1, "IMP": 1, "IMM": 20, "STK": 10, "CLI": 20, "TRA": 6, "CAP": 30,
               "EMP": 10, "FOU": 8, "FIS": 3, "SOC": 2, "ASS": 4, "AUD": 1, "DEC": 2}}
    res = saisie.resultat_saisie(form(), s)
    _, M = report._load_engine(settings)
    a = report.analyser_ratios(M, {"ia": res["ia"], "formulaire": {}})
    assert a["bfr"] == 30 - 8 - 3 - 2 - 4 - 1 == 12
    assert [ligne["cle"] for ligne in a["bfr_detail"]][:5] == ["stocks", "creances", "fournisseurs", "fiscales", "sociales"]
    assert a["tresorerie_nette"] == 4


def test_le_detail_ne_change_pas_la_couverture_des_donnees():
    sans = saisie._ia_vide(form())
    saisie.appliquer(sans, {"N": {"CA": 100, "STK": 10, "FIS": 3}})
    avec = copy.deepcopy(sans)
    saisie.appliquer(avec, {"N": {"CA": 100, "STK": 10, "FIS": 3, "SOC": 2, "ASS": 4, "AUD": 1}})
    assert saisie.couverture_pct(sans) == saisie.couverture_pct(avec)


# ------------------------------------------------------------------ balance
def balance(tmp_path, extra: str = ""):
    p = tmp_path / "balance.csv"
    p.write_text("Compte;Libellé;Débit;Crédit;Solde\n"
                 "311000;Stock;38000000;0;38000000\n411000;Clients;89000000;0;89000000\n401000;Fournisseurs;0;52000000;-52000000\n"
                 "421000;Personnel;0;4000000;-4000000\n431000;CNPS;0;2500000;-2500000\n441000;État;0;6000000;-6000000\n"
                 "701000;Ventes;0;420000000;-420000000\n601000;Achats;290000000;0;290000000\n" + extra, encoding="utf-8")
    return p


def test_balance_detaille_les_dettes_par_compte(tmp_path):
    p = balance(tmp_path, "462000;Associés comptes courants;0;3000000;-3000000\n471000;Créditeurs divers;0;1000000;-1000000\n"
                          "453000;Organisme international;0;500000;-500000\n")
    c = comprehension.comprendre([("balance.csv", p)])
    f = {k: round(v.valeur) for k, v in c.faits.items()}
    assert f[("detail", "dettes_fiscales")] == 6_000_000 and f[("detail", "dettes_sociales")] == 6_500_000
    assert f[("detail", "dettes_associes")] == 3_000_000 and f[("detail", "autres_dettes")] == 1_500_000
    assert f[("passif", "dettes_fiscales_sociales")] == 12_500_000  # inchangé : 42 + 43 + 44


def test_balance_sans_comptes_d_associes_ne_pose_pas_de_detail_inutile(tmp_path):
    c = comprehension.comprendre([("balance.csv", balance(tmp_path))])
    assert ("detail", "dettes_associes") not in c.faits and ("detail", "autres_dettes") not in c.faits


def test_le_detail_de_la_balance_complete_la_sortie_ia(tmp_path):
    c = comprehension.comprendre([("balance.csv", balance(tmp_path, "462000;Associés;0;3000000;-3000000\n"))])
    ia = IAOutput.model_validate({"compte_resultat": {}, "bilan": {}}).model_dump()
    completer(ia, c)
    assert ia["bilan"]["detail"]["dettes_associes"]["valeur"] == 3_000_000 and ia["bilan"]["detail"]["dettes_fiscales"]["valeur"] == 6_000_000


# ------------------------------------------------------------------ rapport
def md_avec(settings, **postes):
    d = donnees()
    d["ia"]["bilan"]["detail"] = {k: {"valeur": v, "confiance": 1.0, "sources": "essai"} for k, v in postes.items()}
    md, _ = rediger_rapport(settings, d)
    return md


def test_la_page_2_detaille_le_bfr_puis_la_tresorerie_nette(settings):
    md = md_avec(settings, dettes_fiscales=3_000_000, dettes_sociales=2_000_000, dettes_associes=4_000_000, autres_dettes=1_000_000)
    page2 = md.split("===PAGE===")[1]
    assert "Le détail de votre besoin en fonds de roulement" in page2
    for libelle in ("Stocks", "+ Créances", "− Dettes fournisseurs", "− Dettes fiscales", "− Dettes sociales", "− Dettes envers les associés", "− Autres dettes"):
        assert f"ligne: {libelle} |" in page2, libelle
    assert "total: = Besoin en fonds de roulement |" in page2 and "etiquette: Puis votre trésorerie nette" in page2
    ordre = [page2.index(m) for m in ("ligne: Stocks", "ligne: + Créances", "ligne: − Dettes fournisseurs", "ligne: − Dettes fiscales", "ligne: − Dettes sociales",
                                      "ligne: − Dettes envers les associés", "ligne: − Autres dettes", "total: = Besoin", "Puis votre trésorerie nette")]
    assert ordre == sorted(ordre)  # l'ordre du récapitulatif de la réunion du 10 décembre


def test_sans_detail_le_rapport_garde_une_ligne_fiscale_et_sociale(settings):
    md, _ = rediger_rapport(settings, donnees())
    page2 = md.split("===PAGE===")[1]
    assert "ligne: − Dettes fiscales et sociales |" in page2 and "ligne: − Dettes fiscales |" not in page2
    assert "total: = Besoin en fonds de roulement |" in page2


def test_pas_de_bloc_bfr_quand_le_calcul_est_impossible(settings):
    d = donnees()
    d["ia"]["bilan"]["actif"]["stocks"] = {"valeur": "NON_DISPONIBLE", "confiance": 0.0, "sources": ""}
    md, _ = rediger_rapport(settings, d)
    assert "Le détail de votre besoin en fonds de roulement" not in md


@pytest.mark.parametrize("bfr_negatif", [False, True])
def test_la_lecture_du_bfr_suit_son_signe(settings, bfr_negatif):
    d = donnees()
    if bfr_negatif:
        d["ia"]["bilan"]["passif"]["dettes_fournisseurs"]["valeur"] = 900_000_000
    md, _ = rediger_rapport(settings, d)
    page2 = md.split("===PAGE===")[1]
    assert ("Vos dettes d'exploitation financent votre activité" in page2) == bfr_negatif
    assert ("votre activité avance de l'argent" in page2) == (not bfr_negatif)
