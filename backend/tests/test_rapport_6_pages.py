"""Rapport « Le Dossier sur mesure » (6 pages) : budget minimum 2027, planning, conformité à 20 obligations, mentions, rendu réel."""
from __future__ import annotations

import copy
import json
import re
import zipfile
from datetime import date
from types import SimpleNamespace

import pytest
from app import budget_obligations as budget
from app import conformite_360, pipeline, planning_obligations, redaction_360, report, schemas
from app.schemas import OBLIGATIONS_CODES
from tests.conftest import PROJECT

EXEMPLE_B = json.loads((PROJECT / "exemples" / "entree_Client_B_entreprise_saine.json").read_text(encoding="utf-8"))
MENTION_BUDGET = ("Estimation indicative du minimum à payer en 2027, établie à partir des textes légaux (Code général des Impôts 2026) et des "
                  "informations que vous avez déclarées. Elle ne remplace pas le calcul définitif, qui dépend de vos chiffres réels.")
PROFIL = {"ca": None, "regime": "TEE", "adherent_cga": False, "commerce": False, "station_service": False, "effectif": 0,
          "masse_salariale": 0, "tva_exoneree": False, "etablissements": False}
OBLIGATIONS_MIXTES = {"it_contrats": "FAIT", "it_registre": "FAIT", "it_visite_medicale": "PAS_FAIT", "it_reglement": "FAIT", "it_delegues": "NE_SAIT_PAS",
                      "mairie_taxes": "FAIT", "mairie_enseigne": "FAIT", "greffe_rccm": "PAS_FAIT", "greffe_be": "FAIT", "greffe_ag": "FAIT",
                      "greffe_etats": "PAS_FAIT", "commerce_prix": "FAIT", "commerce_metrologie": "PAS_CONCERNE", "artci_declaration": "NE_SAIT_PAS"}


def estimer(**profil):
    return budget.estimer({**PROFIL, **profil})


def donnees(**formulaire) -> dict:
    """Entrée du moteur : le cas type « entreprise saine » (125 M F de CA, 15 salariés) et les réponses de l'étape 3."""
    d = copy.deepcopy(EXEMPLE_B)
    d["formulaire"].update({"type_client": "ACTUEL", "commune": "Abidjan", "forme_juridique": "SARL", "obligations": dict(OBLIGATIONS_MIXTES),
                            "activite": {"etablissements": 1, "classee": False, "import_export": False},
                            "financement": {"credit": "OUI", "mensualite": 450000, "besoin": "TRESORERIE", "montant": 15000000, "factures_attente": "OUI"},
                            "cap_2027": {"categorie": "financement", "phrase": "Obtenir un crédit pour acheter un camion"},
                            "mode_donnees": "fichiers", "avis_donne": False})
    d["formulaire"].update(formulaire)
    return d


COUPON_COURT = [{"code": "accepte", "libelle": "J'accepte la proposition d'honoraires ci-dessus"},
                {"code": "entretien", "libelle": "Je souhaite un entretien avant de répondre"}]
COUPON_LONG = [{"code": "pris_connaissance", "libelle": "J'ai pris connaissance de la proposition d'honoraires ci-dessus et je l'accepte sans réserve"},
               {"code": "formule_a", "libelle": "Je retiens la formule A du courrier d'honoraires du cabinet pour l'année 2027"},
               {"code": "entretien", "libelle": "Je souhaite un entretien avec mon collaborateur avant de répondre à ce courrier"}]


def courrier(**valeurs) -> dict:
    """Courrier d'honoraires fictif tel que la page 5 le reçoit (chartes_etablies.donnees_rapport) : montants inventés pour le test."""
    base = {"reference": "DCK/HON-2027/n°901", "type_courrier": "HAUSSE", "honoraire_actuel": 111_000, "honoraire_2027": 133_000, "formules": None,
            "date_effet": "2027-04-01", "date_reponse": "2027-01-15", "socle": "OFFERT", "coupon": COUPON_COURT}
    return {**base, **valeurs}


FORMULES = [{"code": "A", "libelle": "Périmètre limité", "montant": 91_000}, {"code": "B", "libelle": "Périmètre complet", "montant": 147_000}]


def rediger(settings, d: dict, compact: int = 0, avec_ratios: bool = True) -> tuple[str, dict]:
    G, M = report._load_engine(settings)
    d = {**d, "analyse_ratios": report.analyser_ratios(M, d) if avec_ratios else None}  # None : l'analyse a échoué en amont
    return G.rediger(d, compact)


def pages(md: str) -> list[str]:
    return md.split("===PAGE===")


# ------------------------------------------------------------------ budget minimum 2027
def test_budget_tee_adherent_cga_quatre_echeances():
    b = estimer(ca=20_000_000, adherent_cga=True)
    assert [(l["code"], l["montant"]) for l in b["lignes"]] == [("tee", 500_000)]
    assert b["echeances"]["tee_rme"]["dates"] == {"03-31": 125_000, "06-30": 125_000, "09-30": 125_000, "11-30": 125_000}


def test_budget_tee_commerce_taux_reduit_et_demi_pour_adherent():
    assert estimer(ca=20_000_000, commerce=True)["total"] == 800_000
    assert estimer(ca=20_000_000, commerce=True, adherent_cga=True)["total"] == 400_000


def test_budget_microentreprise_economie_de_l_adhesion():
    avec, sans = estimer(ca=100_000_000, regime="RME", adherent_cga=True), estimer(ca=100_000_000, regime="RME")
    assert (avec["total"], sans["total"], sans["economie_cga"], avec["economie_cga"]) == (4_000_000, 6_000_000, 2_000_000, None)


def test_budget_societe_au_reel_simplifie_un_salarie():
    b = estimer(ca=300_000_000, regime="REEL_SIMPLIFIE", effectif=1)
    lignes = {l["code"]: l["montant"] for l in b["lignes"]}
    assert lignes == {"imf": 3_000_000, "patente": 2_000_000, "contributions": 25_200, "its": 0, "cmu": 12_000}
    assert b["echeances"]["imf"]["dates"] == {"04-15": 1_000_000, "06-15": 1_000_000, "09-15": 1_000_000}


def test_budget_cas_de_la_maquette_15_salaries():
    b = estimer(ca=125_000_000, regime="REEL_SIMPLIFIE", effectif=15, masse_salariale=18_000_000)
    assert {l["code"]: l["montant"] for l in b["lignes"]} == {"imf": 3_000_000, "patente": 833_000, "contributions": 504_000, "its": 0, "cmu": 180_000}
    assert (b["total"], b["par_mois"]) == (4_517_000, 376_000)
    assert b["mention"] == MENTION_BUDGET
    assert b["echeances"]["cmu"]["mensuel"] == 15_000


def test_budget_imf_station_service_et_plafond():
    assert {l["code"]: l["montant"] for l in estimer(ca=100_000_000, regime="REEL_SIMPLIFIE", station_service=True)["lignes"]}["imf"] == 590_000
    assert {l["code"]: l["montant"] for l in estimer(ca=100_000_000, regime="REEL_SIMPLIFIE")["lignes"]}["imf"] == 3_000_000  # le minimum légal l'emporte
    assert {l["code"]: l["montant"] for l in estimer(ca=10_000_000_000, regime="REEL_NORMAL")["lignes"]}["imf"] == 35_000_000  # plafond


def test_budget_regime_declare_trop_leger_pour_le_chiffre_d_affaires():
    b = estimer(ca=125_000_000, regime="TEE")
    assert b["regime"] == "RME" and [l["code"] for l in b["lignes"]] == ["rme"]
    assert any("plafond" in h for h in b["hypotheses"])


def test_budget_sans_chiffre_d_affaires_aucun_montant_invente():
    b = estimer(ca=None)
    assert b["lignes"] == [] and b["total"] == 0 and b["ca_connu"] is False and b["par_mois"] == 0
    assert any("non disponible" in h for h in b["hypotheses"])


def test_budget_arrondi_et_hors_tva():
    assert budget.arrondi(25_234) == 25_200 and budget.arrondi(833_333) == 833_000 and budget.arrondi(-1_250_400) == -1_250_000
    assert "Hors TVA" in estimer(ca=20_000_000)["hypotheses"][-1]


# ------------------------------------------------------------------ planning 2027
@pytest.mark.parametrize("legale,periodicite,attendu", [
    (date(2027, 5, 30), "Annuelle", date(2027, 4, 30)),       # un mois avant
    (date(2027, 4, 15), "Trimestrielle", date(2027, 3, 15)),
    (date(2027, 3, 31), "Annuelle", date(2027, 2, 28)),       # fin de mois : le mois précédent n'a pas de 31
    (date(2027, 3, 15), "Mensuelle", date(2027, 3, 10)),      # cinq jours avant pour une règle mensuelle
    (date(2027, 1, 15), "Annuelle", date(2027, 1, 15)),       # janvier 2027 : la date légale
    (date(2027, 1, 31), "Annuelle", date(2027, 1, 31)),
    (date(2027, 1, 15), "Mensuelle", date(2027, 1, 15)),
])
def test_planning_date_dc_knowing(legale, periodicite, attendu):
    assert planning_obligations.date_cabinet(legale, periodicite, planning_obligations.charger()["parametres"]) == attendu


def test_planning_pieces_a_transmettre_sans_decalage():
    prm = planning_obligations.charger()["parametres"]
    assert planning_obligations.date_cabinet(date(2027, 3, 5), "Mensuelle", prm, "aucun") == date(2027, 3, 5)


def test_planning_tee_sans_salarie_ni_cnps_ni_retenues():
    profil = {"type_client": "ACTUEL", "effectif": 0, "forme_juridique": "EI", "regime": "TEE", "obligations": {}, "activite": {}}
    textes = " ".join(e["obligation"] + e["administration"] for e in planning_obligations.echeances(profil))
    assert "CNPS" not in textes and "retenues" not in textes and "fraction de la TEE" in textes
    assert all(e["cabinet"] <= e["legale"] for e in planning_obligations.echeances(profil))
    assert not [e for e in planning_obligations.echeances({**profil, "regime": "REEL_SIMPLIFIE"}) if "TEE" in e["obligation"]]


def test_planning_employeur_au_reel_avec_montants_du_budget():
    profil = {"type_client": "ACTUEL", "effectif": 15, "forme_juridique": "SARL", "regime": "REEL_SIMPLIFIE", "obligations": {}, "activite": {}}
    b = estimer(ca=125_000_000, regime="REEL_SIMPLIFIE", effectif=15, masse_salariale=18_000_000)
    lignes = planning_obligations.prochaines(profil, b, n=8)
    assert len(lignes) == 8 and [l["legale"] for l in lignes] == sorted(l["legale"] for l in lignes)
    textes = {l["obligation"]: l["montant_texte"] for l in lignes}
    assert textes["Cotisations CNPS et CMU du mois précédent"] == "15 000 F + CNPS"
    assert "1 000 000 F" in [l["montant_texte"] for l in lignes if "minimum forfaitaire" in l["obligation"]]
    assert sum("Cotisations CNPS" in l["obligation"] for l in lignes) == 1  # une ligne par obligation mensuelle
    assert any(l["a_confirmer"] for l in planning_obligations.prochaines(profil, b, n=12))
    assert len(planning_obligations.prochaines(profil, b, n=3)) == 3


def test_planning_libelle_des_dates():
    assert planning_obligations.libelle_date(date(2027, 5, 1)) == "1er mai" and planning_obligations.libelle_date(date(2027, 9, 15)) == "15 sept."


# ------------------------------------------------------------------ conformité : 20 obligations
def test_les_20_obligations_sont_celles_du_formulaire():
    assert set(conformite_360.OBLIGATIONS) == set(OBLIGATIONS_CODES) and len(OBLIGATIONS_CODES) == 20
    assert sorted(c for _, _, _, codes in conformite_360.GROUPES for c in codes) == sorted(OBLIGATIONS_CODES)
    assert sum(g[2] for g in conformite_360.GROUPES) == 100


def conformite(settings, d):
    _, M = report._load_engine(settings)
    socle = M.score_conformite(d, M.calc(d))
    return socle, conformite_360.evaluer(d, socle)


def test_sans_reponse_elargie_la_note_reste_celle_du_socle(settings):
    socle, conf = conformite(settings, donnees(obligations={}))
    assert conf["score"] == socle["score"] and conf["grade"] == socle["grade"] and conf["groupes"] == [] and conf["score_elargi"] is None
    assert conf["lignes"] == socle["lignes"] and conf["alertes"] == socle["alertes"]


def test_ponderation_60_socle_40_obligations_elargies(settings):
    socle, tout_fait = conformite(settings, donnees(obligations={c: "FAIT" for c in OBLIGATIONS_CODES}))
    _, aucune = conformite(settings, donnees(obligations={c: "PAS_FAIT" for c in OBLIGATIONS_CODES}))
    assert tout_fait["score_elargi"] == 100 and tout_fait["score"] == round(0.6 * socle["score"] + 40)
    assert aucune["score_elargi"] == 0 and aucune["score"] == round(0.6 * socle["score"])
    assert tout_fait["non_conformes"] == [] and len(aucune["non_conformes"]) == 20


def test_je_ne_sais_pas_et_pas_concerne_ne_comptent_pas(settings):
    socle, conf = conformite(settings, donnees(obligations={c: ("NE_SAIT_PAS" if i % 2 else "PAS_CONCERNE") for i, c in enumerate(OBLIGATIONS_CODES)}))
    assert conf["score"] == socle["score"] and conf["score_elargi"] is None and conf["non_conformes"] == []
    assert conf["a_verifier"] and all(isinstance(x, str) for x in conf["a_verifier"])


def test_obligations_mixtes_notes_groupe_par_groupe(settings):
    socle, conf = conformite(settings, donnees())
    groupes = {g["code"]: g for g in conf["groupes"]}
    assert groupes["inspection"]["part"] == 0.75 and groupes["mairie"]["part"] == 1 and groupes["greffe"]["part"] == 0.5
    assert groupes["artci"]["part"] is None and "Données personnelles (ARTCI)" in " ".join(conf["a_verifier"])
    assert round(conf["score_elargi"]) == round((30 * 0.75 + 15 + 25 * 0.5 + 10) / 80 * 100)
    assert [x["code"] for x in conf["non_conformes"]] == ["it_visite_medicale", "greffe_rccm", "greffe_etats"]
    assert {x["appli"] for x in conf["non_conformes"]} == {"RH Flow", "Legal Flow"}
    assert any("Tribunal de commerce" in a[1] for a in conf["alertes"] if a[0] == "warn")
    assert len(conf["lignes"]) == len(socle["lignes"]) + 4  # les 4 groupes évalués s'ajoutent aux lignes du socle (artci : pas évalué)


def test_inspection_du_travail_absente_sans_salarie(settings):
    d = donnees(obligations={"mairie_taxes": "FAIT"})
    d["entreprise"]["effectif"] = 0
    _, conf = conformite(settings, d)
    groupes = {g["code"]: g for g in conf["groupes"]}
    assert "inspection" not in groupes and "ciapol" not in groupes and "douanes" not in groupes  # pas concernée : rien à signaler
    assert groupes["mairie"]["part"] is None or groupes["mairie"]["faits"] == ["mairie_taxes"]
    assert groupes["greffe"]["part"] is None and groupes["greffe"]["inconnus"]  # question sans réponse : à vérifier, jamais pénalisée


def test_retards_du_socle_dans_les_points_a_traiter(settings):
    d = donnees(obligations={})
    d["ia"]["conformite"]["dgi"]["statut"] = "EN_RETARD"
    d["ia"]["conformite"]["fne"]["statut"] = "NON_ACTIVE"
    _, conf = conformite(settings, d)
    assert [x["code"] for x in conf["non_conformes"]] == ["dgi", "fne"] and conf["non_conformes"][0]["appli"] == "ComptaFlow"
    assert {x["couleur"] for x in conf["lignes_rapport"] if x["nom"] in ("Impôts (DGI)", "Facture électronique (FNE)")} == {"rouge"}


def test_compute_utilise_la_conformite_elargie(settings):
    d = donnees()
    d["ia"] = copy.deepcopy(EXEMPLE_B["ia"])
    faits = report.compute(settings, d)
    _, conf = conformite(settings, d)
    assert faits["score_conformite"] == conf["score"] and faits["grade_conformite"] == conf["grade"]
    assert any("Tribunal de commerce" in a["texte"] for a in faits["alertes"])


# ------------------------------------------------------------------ Markdown : 6 pages et mentions
def test_six_pages_dans_l_ordre_de_la_maquette(settings):
    md, resume = rediger(settings, donnees())
    p = pages(md)
    assert len(p) == 6 and md.count("===PAGE===") == 5
    for page, titre in zip(p, ("Prise de mesures", "Mesure 01 · Performance", "Mesure 02 · Conformité", "Mesure 03 · Bancabilité", "La retouche", "Annexe")):
        assert re.search(rf"^# {re.escape(titre)}", page, re.M), titre
    assert resume["plan"] and resume["bancabilite"] == "bancable" and resume["budget_minimum"] == 4_517_000 and resume["mode_compact"] == 0


def test_page_1_prise_de_mesures(settings):
    p1 = pages(rediger(settings, donnees())[0])[0]
    assert "```scores" in p1 and re.search(r"^Bancabilité \| Bancable \|", p1, re.M)
    assert "Client_B" in p1 and "15 salariés · réel simplifié" in p1 and "16 décembre 2026" in p1
    assert "Vous repartez avec" in p1 and "27 22 42 14 43" in p1


def test_page_2_ruban_mesures_et_valeur_en_francs(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["charges_personnel"]["valeur"] = 36_000_000  # marge plus faible : le levier « 2 points » apparaît
    p2 = pages(rediger(settings, d)[0])[1]
    assert "```graphique repartition" in p2 and "Bénéfice |" in p2 and "#FFD700" in p2
    assert "Évolution des ventes" in p2 and "repère du cabinet" in p2 and "```jauges" in p2 and "Ce que ces mesures valent en francs" in p2 and "```chiffres" in p2
    assert "2 points de marge" in p2


def test_page_2_perte_sans_ruban_mais_une_phrase(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["charges_personnel"]["valeur"] = 90_000_000
    p2 = pages(rediger(settings, d)[0])[1]
    assert "```graphique" not in p2 and "il ne reste aucun bénéfice" in p2


def test_page_3_mention_obligatoire_budget_et_planning(settings):
    p3 = pages(rediger(settings, donnees())[0])[2]
    assert p3.index(MENTION_BUDGET) < p3.index("Votre planning 2027") < p3.index("Votre budget minimum 2027")
    assert "4 517 000 F" in p3 and "376 000 F" in p3 and "3 000 000 F" in p3 and "833 000 F" in p3 and "180 000 F" in p3
    assert "| Date légale | Notre date | Obligation | Administration | Minimum estimé |" in p3
    assert "15 avr. | 15 mars" in p3 and "Hors TVA" in p3
    assert "*" in p3 and "Date à confirmer" in p3  # DISA : date à confirmer signalée


def test_page_3_economie_du_centre_de_gestion_pour_un_non_adherent(settings):
    d = donnees(type_client="PROSPECT", regime_fiscal_declare="RME")
    d["ia"]["compte_resultat"]["chiffre_affaires_ht"]["valeur"] = 100_000_000
    d["entreprise"]["effectif"] = 0
    p3 = pages(rediger(settings, d)[0])[2]
    assert "économiseriez 2 000 000 F par an" in p3


def test_page_4_bancabilite_et_pieces_a_reunir(settings):
    p4 = pages(rediger(settings, donnees())[0])[3]
    assert "Crédit en cours : **oui**" in p4 and "Avance sur factures clients" in p4 and "4 ratios BCEAO sur 4 respectés" in p4
    assert "□ Attestation de régularité fiscale" in p4 and "□ Liste des factures clients en attente" in p4
    assert p4.count("{vert} Atteint") >= 4


def test_un_retard_ne_rend_jamais_non_bancable(settings):
    d = donnees(obligations={c: "PAS_FAIT" for c in OBLIGATIONS_CODES})
    d["ia"]["conformite"]["dgi"]["statut"] = "EN_RETARD"
    d["ia"]["conformite"]["cnps"]["statut"] = "EN_RETARD"
    md, resume = rediger(settings, d)
    p4 = pages(md)[3]
    assert resume["bancabilite"] == "bancable" and "Pas encore bancable" not in md and "Bancable" in p4
    assert "ce n'est pas un préalable" in p4


def test_pas_encore_bancable_si_perte(settings):
    d = donnees()
    d["ia"]["compte_resultat"]["charges_personnel"]["valeur"] = 90_000_000
    md, resume = rediger(settings, d)
    assert resume["bancabilite"] == "pas_encore_bancable" and "Renforcer d'abord votre dossier" in pages(md)[3]


def test_page_5_cap_2027_retouche_et_decision(settings):
    p5 = pages(rediger(settings, donnees())[0])[4]
    assert "Obtenir un crédit pour acheter un camion" in p5 and "dossier de financement" in p5
    assert "| Ce que la mesure a révélé | Ce que nous faisons | Où c'est prévu |" in p5 and "Legal Flow" in p5 and "RH Flow" in p5
    assert "```decision" in p5 and "J'accepte la proposition" in p5 and "Nom et signature du dirigeant" in p5
    assert "titre: Votre charte d'honoraires 2027" in p5  # sans courrier confirmé : l'honoraire calculé (voir test_honoraires_calcules.py)


def test_page_5_prospect_sans_mention_du_courrier(settings):
    p5 = pages(rediger(settings, donnees(type_client="PROSPECT"))[0])[4]
    assert "votre courrier remplace" not in p5 and "titre: Votre offre DC-KNOWING" in p5


def test_aucun_frais_ni_document_d_honoraires_inventes(settings):
    md, _ = rediger(settings, donnees())
    assert "10 000" not in md and "frais d'entrée" not in md.lower() and "additif" not in md
    assert "proposition d'honoraires" not in md  # le document qu'une ancienne version de la page promettait n'existe pas


def test_page_5_courrier_confirme_remplace_la_proposition(settings):
    d = donnees()
    d["charte"] = courrier()
    p5 = pages(rediger(settings, d)[0])[4]
    assert "titre: Votre courrier d'honoraires 2027" in p5 and "etiquette: Courrier DCK/HON-2027/n°901" in p5
    assert "ligne: Honoraire mensuel actuel | 111\u00a0000\u00a0F\u00a0CFA" in p5 and "total: Honoraire mensuel 2027 | 133\u00a0000\u00a0F\u00a0CFA" in p5
    assert "Date d'effet : 1er avril 2027." in p5 and "Réponse attendue au plus tard le 15 janvier 2027." in p5
    assert "Socle applications : 10 000 F par mois, offert d'avril à juin 2027, à payer dès juillet 2027." in p5
    assert "cases: J'accepte la proposition d'honoraires ci-dessus | Je souhaite un entretien avant de répondre" in p5
    assert "Votre proposition d'honoraires 2027" not in p5 and "votre courrier remplace la proposition" not in p5
    assert "Nom et signature du dirigeant" in p5 and "Je réfléchis" not in p5


def test_page_5_courrier_a_deux_formules_et_socle_inclus(settings):
    d = donnees()
    d["charte"] = courrier(type_courrier="FORMULES", honoraire_2027=None, formules=FORMULES, socle="INCLUS")
    p5 = pages(rediger(settings, d)[0])[4]
    assert "ligne: Formule A · Périmètre limité | 91\u00a0000\u00a0F\u00a0CFA" in p5 and "ligne: Formule B · Périmètre complet | 147\u00a0000\u00a0F\u00a0CFA" in p5
    assert "total:" not in p5 and "Socle applications : inclus." in p5 and "10 000" not in p5


def test_page_5_courrier_ne_dit_que_ce_que_le_courrier_dit(settings):
    d = donnees()
    d["charte"] = courrier(type_courrier="MAINTIEN", honoraire_actuel=None, date_effet=None, date_reponse=None, socle="NON_PRECISE")
    p5 = pages(rediger(settings, d)[0])[4]
    assert "total: Honoraire mensuel maintenu en 2027 | 133\u00a0000\u00a0F\u00a0CFA" in p5
    assert "Honoraire mensuel actuel" not in p5 and "Date d'effet" not in p5 and "Réponse attendue" not in p5
    assert "Socle" not in p5 and "10 000" not in p5
    d["charte"] = courrier(honoraire_actuel=None, honoraire_2027=None)
    assert "Le détail de vos honoraires figure dans votre courrier." in pages(rediger(settings, d)[0])[4]


def test_page_5_charte_vide_ou_absente_donne_la_meme_page(settings):
    ref = pages(rediger(settings, donnees())[0])[4]
    for vide in (None, {}):
        d = donnees()
        d["charte"] = vide
        assert pages(rediger(settings, d)[0])[4] == ref
    assert "Votre honoraire 2027" in ref and "Honoraire annuel 2027" in ref


@pytest.mark.parametrize("compact", [0, 1, 2])
@pytest.mark.parametrize("variante", ["hausse", "formules"])
def test_courrier_toujours_six_pages_balisees(settings, variante, compact):
    d = donnees()
    d["charte"] = courrier(coupon=COUPON_LONG) if variante == "hausse" else courrier(type_courrier="FORMULES", honoraire_2027=None, formules=FORMULES, coupon=COUPON_LONG)
    md, _ = rediger(settings, d, compact)
    assert md.count("===PAGE===") == 5 and md.count("```") % 2 == 0 and "None" not in md


def test_page_6_annexe_liste_tous_les_ratios(settings):
    p6 = pages(rediger(settings, donnees())[0])[5]
    ref = redaction_360.referentiel()
    assert all(r["libelle"] in p6 for r in ref.values()) and p6.count("{titre}") == 3
    assert "<!-- table: petit" in p6 and "Normes BCEAO" in p6 and "2026-12-09" in p6


@pytest.mark.parametrize("mode,attendu,absent", [
    ("saisie", "Établi sur vos déclarations, sans examen de documents.", "sur vos seuls documents"),
    ("mixte", "Établi sur vos documents, complétés par des chiffres que vous avez déclarés.", "sur vos seuls documents"),
    ("fichiers", "Diagnostic établi sur vos seuls documents. Ni audit, ni certification des comptes, ni avis juridique.", "déclarations"),
])
def test_mentions_selon_le_mode_des_donnees(settings, mode, attendu, absent):
    md, _ = rediger(settings, donnees(mode_donnees=mode))
    assert attendu in md and absent not in pages(md)[4]
    assert "Ni audit, ni certification des comptes, ni avis juridique." in pages(md)[4]
    assert (redaction_360.MENTION_DONNEES[mode] in pages(md)[0]) if mode in redaction_360.MENTION_DONNEES else True


def test_remerciement_seulement_si_l_avis_est_donne(settings):
    assert redaction_360.MERCI_AVIS in pages(rediger(settings, donnees(avis_donne=True))[0])[4]
    assert redaction_360.MERCI_AVIS not in rediger(settings, donnees(avis_donne=False))[0]


def test_sans_analyse_de_ratios_les_pages_se_degradent_sans_erreur(settings):
    md, resume = rediger(settings, donnees(), avec_ratios=False)
    p = pages(md)
    assert len(p) == 6 and resume["bancabilite"] is None
    assert "n'ont pas pu être calculées" in p[1] and "Non évaluée" in p[0] and "nous la mesurerons avec votre balance" in p[3]
    assert "n'ont pas pu être calculées" in p[5]


def test_fonds_propres_negatifs_pas_de_bon_sur_l_endettement(settings):
    d = donnees()
    d["ia"]["bilan"]["passif"]["capitaux_propres"]["valeur"] = -5_000_000
    md, _ = rediger(settings, d)
    ligne = next(l for l in md.splitlines() if l.startswith("| Endettement"))
    assert "Fonds propres négatifs" in ligne and "{rouge} À corriger" in ligne and "Bon" not in ligne


@pytest.mark.parametrize("cas", ["saine", "perte", "pire", "zero"])
@pytest.mark.parametrize("compact", [0, 1, 2])
def test_toujours_six_pages_balisees_a_chaque_niveau(settings, cas, compact):
    d = donnees()
    if cas == "perte":
        d["ia"]["compte_resultat"]["charges_personnel"]["valeur"] = 52_000_000
    elif cas == "pire":
        d["entreprise"]["effectif"] = 40
        d["formulaire"].update({"obligations": {c: "PAS_FAIT" for c in OBLIGATIONS_CODES}, "activite": {"etablissements": 3, "classee": True, "import_export": True}})
        d["ia"]["conformite"]["dgi"]["statut"] = d["ia"]["conformite"]["cnps"]["statut"] = "EN_RETARD"
    elif cas == "zero":
        d["entreprise"]["effectif"] = 0
        d["formulaire"].update({"obligations": {}, "regime_fiscal_declare": "TEE", "type_client": "REACTIVER", "financement": None, "cap_2027": None, "mode_donnees": "saisie"})
    md, resume = rediger(settings, d, compact)
    assert md.count("===PAGE===") == 5 and resume["mode_compact"] == compact and MENTION_BUDGET in md
    assert md.count("```") % 2 == 0 and "None" not in md and "nan" not in md.lower().split()


def test_le_niveau_compact_raccourcit_le_rapport(settings):
    d = donnees(obligations={c: "PAS_FAIT" for c in OBLIGATIONS_CODES})
    longueurs = [len(rediger(settings, d, c)[0]) for c in (0, 1, 2)]
    assert longueurs[0] > longueurs[1] > longueurs[2]


# ------------------------------------------------------------------ formats
def test_formats_francs_pourcentages_et_durees():
    f = redaction_360
    assert (f.francs(125_000_000), f.francs(6_750_000), f.francs(450_000), f.francs(-1_500_000), f.francs(None)) == ("125 M F", "6,8 M F", "450 000 F", "−1,5 M F", "n.d.")
    assert (f.francs_pleins(4_517_000), f.pourcent(-12.34), f.pourcent(5.9, True), f.duree(37), f.date_fr("2026-12-16")) == \
        ("4 517 000 F", "−12,3 %", "+5,9 %", "un mois", "16 décembre 2026")
    assert f.nette("a | b\n c") == "a / b c" and f.liste(["a", "b", "c"]) == "a, b et c" and f.liste(["a"]) == "a"
    assert f.phrase_courte("Vos ventes progressent de 5,9 % : vos clients vous font confiance. Autre phrase.") == "Vos clients vous font confiance."


# ------------------------------------------------------------------ pipeline : type de client et remerciement
def test_build_data_porte_le_type_de_client():
    for type_client in ("ACTUEL", "REACTIVER", "PROSPECT"):
        form = schemas.DepotForm(raison_sociale="Société X", secteur="Commerce et distribution", effectif=3, contact_nom="Awa K", contact_email="a@b.ci",
                                 contact_telephone="0767131993", type_client=type_client, jour_evenement="2026-12-16", consentement=True)
        assert pipeline.build_data(form, "JPO-2026-0001", EXEMPLE_B["ia"])["formulaire"]["type_client"] == type_client


@pytest.mark.parametrize("ligne,type_client,attendu", [
    ({"note_globale": 8, "type_client": "ACTUEL"}, "ACTUEL", True),
    ({"note_globale": 8, "type_client": "REACTIVER"}, "REACTIVER", True),
    (None, "ACTUEL", False),
    ({"type_client": "ACTUEL"}, "ACTUEL", False),            # ligne présente mais sans réponse (cap 2027 seulement)
    ({"note_globale": 8, "type_client": "PROSPECT"}, "PROSPECT", False),  # un prospect n'a pas d'enquête de satisfaction
])
def test_avis_donne(ligne, type_client, attendu):
    p = object.__new__(pipeline.Pipeline)
    p.db = SimpleNamespace(satisfaction_for=lambda _id: ligne)
    assert p._avis_donne("job", type_client) is attendu


def test_avis_donne_panne_de_lecture_ne_bloque_pas_le_rapport():
    def panne(_id):
        raise RuntimeError("base indisponible")
    p = object.__new__(pipeline.Pipeline)
    p.db = SimpleNamespace(satisfaction_for=panne)
    assert p._avis_donne("job", "ACTUEL") is False


# ------------------------------------------------------------------ rendu réel : Node + LibreOffice
def _outils(settings) -> bool:
    return bool(settings.real_soffice and settings.node_path and any((d / "node_modules" / "docx").exists() for d in (settings.word_dir, settings.project_dir)))


@pytest.mark.parametrize("cas", ["saine", "pire", "courrier", "courrier_formules_pire"])
def test_rendu_reel_exactement_six_pages(settings, tmp_path, cas):
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») et LibreOffice sont nécessaires")
    settings.soffice_path = settings.real_soffice
    d = donnees()
    if cas in ("pire", "courrier_formules_pire"):
        d["entreprise"]["effectif"] = 40
        d["formulaire"].update({"obligations": {c: "PAS_FAIT" for c in OBLIGATIONS_CODES}, "activite": {"etablissements": 3, "classee": True, "import_export": True}})
        d["ia"]["conformite"]["dgi"]["statut"] = d["ia"]["conformite"]["cnps"]["statut"] = "EN_RETARD"
    if cas == "courrier":
        d["charte"] = courrier(coupon=COUPON_LONG)
    elif cas == "courrier_formules_pire":  # le plus long : deux formules, socle, date d'effet, trois choix longs, dossier chargé
        d["charte"] = courrier(type_courrier="FORMULES", honoraire_2027=None, formules=FORMULES, coupon=COUPON_LONG)
    res = report.build_report(settings, d, tmp_path, "Diagnostic_test")
    assert res.pages == 6 and res.pdf and res.pdf.exists()
    if cas.startswith("courrier"):  # la page 5 reste d'un seul tenant : courrier, choix du coupon et contact sur la même page
        import pdfplumber
        with pdfplumber.open(res.pdf) as pdf:
            texte5 = pdf.pages[4].extract_text() or ""
        assert "Votre courrier d'honoraires 2027" in texte5 and "Votre décision".upper() in texte5.upper() and "Votre collaborateur vous attend" in texte5
    with zipfile.ZipFile(res.docx) as z:
        texte = z.read("word/document.xml").decode("utf-8")
    for fragment in ("Prise de mesures", "Mesure 01", "Mesure 02", "Mesure 03", "La retouche", "Annexe", "Votre budget minimum 2027", "Votre décision"):
        assert fragment in texte
    assert MENTION_BUDGET in texte


# ------------------------------------------------------------------ rendu réel : page 5 avec l'honoraire calculé (sans courrier)
def sans_espaces_speciaux(texte: str) -> str:
    return re.sub(r"[\s\u00a0\u202f]+", " ", texte)


def cas_honoraire(cas: str) -> tuple[dict, list[str]]:
    """Dossier du cas et fragments que la page 5 imprimée doit montrer. « pire » : dossier chargé (40 salariés, tout en retard), le plus
    long des rapports ; « minimum » : le minimum de 60 000 F joue ; « actuel » : l'honoraire actuel du client s'ajoute à la carte."""
    d = donnees()
    cr = d["ia"]["compte_resultat"]
    if cas.endswith("pire"):
        d["entreprise"]["effectif"] = 40
        d["formulaire"].update({"obligations": {c: "PAS_FAIT" for c in OBLIGATIONS_CODES}, "activite": {"etablissements": 3, "classee": True, "import_export": True}})
        d["ia"]["conformite"]["dgi"]["statut"] = d["ia"]["conformite"]["cnps"]["statut"] = "EN_RETARD"
    if cas.startswith("calcule_ancien"):
        return d, ["Votre charte d'honoraires 2027", "125 000 000 F CFA", "1 250 000 F CFA", "104 167 F CFA", "lu dans vos documents"]
    if cas.startswith("minimum"):
        cr["chiffre_affaires_ht"]["valeur"] = 4_000_000
        # la ligne « Le minimum annuel s'applique » est une des premières retirées quand le rapport se resserre (dossier chargé)
        return d, ["Votre charte d'honoraires 2027", "4 000 000 F CFA", "60 000 F CFA", "5 000 F CFA", *([] if cas.endswith("pire") else ["Le minimum annuel s'applique"])]
    if cas.startswith("actuel_minimum"):  # minimum du barème (60 000) au-dessus d'un honoraire actuel de 48 000 F par an : la carte est calculée
        cr["chiffre_affaires_ht"]["valeur"] = 4_000_000
        d["formulaire"]["honoraire_actuel"] = {"montant": 48_000, "periode": "A"}
        return d, ["Votre charte d'honoraires 2027", "Honoraire actuel", "48 000 F CFA par an", "60 000 F CFA", "5 000 F CFA"]
    if cas.startswith("actuel"):
        d["formulaire"]["honoraire_actuel"] = {"montant": 100_000, "periode": "M"}
        return d, ["Votre charte d'honoraires 2027", "Honoraire actuel", "100 000 F CFA par mois", "1 250 000 F CFA", "104 167 F CFA"]
    if cas.startswith("inferieur"):  # le barème (1 250 000 par an) donne moins que l'honoraire actuel (2 400 000 par an) : aucun montant écrit
        d["formulaire"]["honoraire_actuel"] = {"montant": 200_000, "periode": "M"}
        # la phrase se lit sur deux lignes imprimées, entrecoupée de la carte voisine : on cherche ses deux moitiés
        return d, ["Votre charte d'honoraires 2027", "sera confirmé avec votre collaborateur", "à partir de votre situation actuelle"]
    if cas.startswith("prospect"):
        d["formulaire"].update({"type_client": "PROSPECT", "ca_exact": 125_000_000})
        return d, ["Aperçu", "Votre offre DC-KNOWING", "1 250 000 F CFA", "que vous avez indiqué"]
    if cas.startswith("sur_devis"):
        cr["chiffre_affaires_ht"]["valeur"] = 250_000_000
        return d, ["sont établis sur devis par votre collaborateur"]
    d["formulaire"].update({"type_client": "PROSPECT", "ca_exact": 50_000_000})  # écart : 50 M écrits contre 125 M dans les documents
    return d, ["Aperçu", "sera calculé avec votre collaborateur", "diffère de celui de vos documents"]


def page_5_imprimee(pdf_path, attendus: list[str], interdits: tuple[str, ...] = ()) -> None:
    """La carte, le bloc de décision et le contact sont sur la même page imprimée, et le rapport garde l'annexe en dernière page.
    Les comparaisons ignorent la casse : les étiquettes des cartes s'impriment en capitales."""
    import pdfplumber
    with pdfplumber.open(pdf_path) as pdf:
        textes = [sans_espaces_speciaux(p.extract_text() or "") for p in pdf.pages]
    assert len(textes) == 6 and "Annexe" in textes[5]
    p5 = textes[4].casefold()
    for fragment in ("Votre décision", "Votre collaborateur vous attend", "Vos deux documents", *attendus):
        assert fragment.casefold() in p5, fragment
    for fragment in interdits:
        assert fragment.casefold() not in p5, fragment


CAS_RENDU = ["calcule_ancien", "minimum_pire", "actuel_pire", "actuel_minimum", "inferieur_pire", "prospect", "sur_devis", "ecart"]


@pytest.mark.parametrize("cas", CAS_RENDU)
def test_rendu_reel_honoraire_calcule_six_pages(settings, tmp_path, cas):
    """Chaque carte de la page 5 (calculée avec ou sans honoraire actuel, au minimum, sur devis, à calculer, honoraire actuel supérieur au
    barème, prospect, ancien client) : six pages après resserrement (compact 0, 1, 2 essayés tour à tour), page 5 d'un seul tenant."""
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») et LibreOffice sont nécessaires")
    settings.soffice_path = settings.real_soffice
    d, attendus = cas_honoraire(cas)
    res = report.build_report(settings, d, tmp_path, "Diagnostic_test")
    assert res.pages == 6 and res.pdf and res.pdf.exists()
    interdits = ("Honoraire annuel 2027", "Barème") if cas.startswith("inferieur") else ()
    page_5_imprimee(res.pdf, attendus, interdits)


@pytest.mark.parametrize("compact", [1, 2])
@pytest.mark.parametrize("cas", ["actuel_pire", "actuel_minimum"])
def test_rendu_reel_honoraire_calcule_tient_aux_niveaux_resserres(settings, tmp_path, cas, compact):
    """Les cartes les plus longues (honoraire actuel, minimum) imprimées aux niveaux resserrés : six pages, page 5 d'un seul tenant.
    Le niveau 0 n'est pas testé seul : il dépasse six pages avec n'importe quelle carte, y compris un courrier d'honoraires, c'est
    justement pourquoi build_report resserre (voir test_rendu_reel_exactement_six_pages)."""
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») et LibreOffice sont nécessaires")
    settings.soffice_path = settings.real_soffice
    d, attendus = cas_honoraire(cas)
    G, M = report._load_engine(settings)
    md, _ = G.rediger({**d, "analyse_ratios": report.analyser_ratios(M, d)}, compact)
    md_path, docx = tmp_path / "niveau.md", tmp_path / "niveau.docx"
    md_path.write_text(md, encoding="utf-8")
    report._render_docx(settings, md_path, docx)
    pdf = report._to_pdf(settings, docx, tmp_path)
    assert pdf and report._count_pages(pdf) == 6
    page_5_imprimee(pdf, attendus)
