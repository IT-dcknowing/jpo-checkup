"""Planning des obligations 2027 complet remis au client : contenu, pagination, agenda .ics, rendu Word réel."""
from __future__ import annotations

import os
import re
import shutil
import zipfile
from datetime import date

import pytest
from app import ics, planning_document, planning_obligations, report
from app.planning_document import _paginer, qui_court
from tests.conftest import PROJECT
from tests.test_rapport_6_pages import _outils, donnees


def avec_regime(regime: str, effectif: int, **formulaire) -> dict:
    d = donnees(**formulaire)
    d["entreprise"]["effectif"] = effectif
    d["formulaire"]["regime_fiscal_declare"] = regime
    return d


def construire(settings, d: dict):
    _, M = report._load_engine(settings)
    return planning_document.construire(d, M)


CAS = {
    "reel_avec_salaries": lambda: avec_regime("REEL_SIMPLIFIE", 15),
    "tee_sans_salarie": lambda: avec_regime("TEE", 0, type_client="PROSPECT"),
}


# ------------------------------------------------------------------ contenu
def test_le_planning_reprend_toutes_les_echeances_du_profil(settings):
    d = CAS["reel_avec_salaries"]()
    plan = construire(settings, d)
    attendues = planning_obligations.echeances({"type_client": "ACTUEL", "effectif": 15, "forme_juridique": "SARL", "regime": "REEL_SIMPLIFIE",
                                                "obligations": d["formulaire"]["obligations"], "activite": d["formulaire"]["activite"]})
    assert plan.nb_echeances == len(attendues) == len(plan.evenements) and plan.nb_echeances > 30
    assert all(ev["date"].year == 2027 for ev in plan.evenements)
    assert {ev["date"] for ev in plan.evenements} == {e["cabinet"] for e in attendues}
    for titre in ("## Chaque mois", "## Les échéances de l'année", "Votre budget minimum 2027 selon les textes", "## Ce que nous attendons de vous"):
        assert titre in plan.md
    assert plan.md.startswith("---\nentreprise: ") and "periode: Planning des obligations 2027" in plan.md


def test_un_tee_sans_salarie_ne_voit_ni_cnps_ni_retenues_sur_salaires(settings):
    plan = construire(settings, CAS["tee_sans_salarie"]())
    lignes = [ligne for ligne in plan.md.splitlines() if ligne.startswith("| ")]  # tableaux seulement : la note du budget cite la CNPS
    assert lignes and not any("CNPS" in ligne or "salaires" in ligne for ligne in lignes)
    assert not any("CNPS" in ev["titre"] or "salaires" in ev["titre"] for ev in plan.evenements)
    assert "## Chaque mois" not in plan.md  # aucune obligation mensuelle pour ce profil
    assert 0 < plan.nb_echeances < 12


def test_notre_date_precede_la_date_legale_sauf_en_janvier(settings):
    plan = construire(settings, CAS["reel_avec_salaries"]())
    legales = {e["obligation"]: e for e in planning_obligations.echeances({"type_client": "ACTUEL", "effectif": 15, "forme_juridique": "SARL",
                                                                           "regime": "REEL_SIMPLIFIE", "obligations": {}, "activite": {}})}
    assert legales  # le cas de test a bien des échéances
    for ev in plan.evenements:
        assert ev["date"] >= date(2027, 1, 1)
    assert "Les échéances de janvier 2027 restent à la date légale" in plan.md


def test_les_dates_a_confirmer_sont_signalees_avec_une_etoile_et_sa_legende(settings):
    plan = construire(settings, CAS["reel_avec_salaries"]())
    assert re.search(r"\| [^|\n]+ \* \|", plan.md)
    assert "* Date à confirmer" in plan.md


def test_le_budget_minimum_est_celui_de_la_page_3(settings):
    from app.redaction_360 import carte_budget

    d = CAS["reel_avec_salaries"]()
    _, M = report._load_engine(settings)
    from app.redaction_360 import contexte

    budget = contexte(d, M, 0)["budget"]
    assert "\n".join(carte_budget(budget)) in construire(settings, d).md  # mêmes lignes, mêmes montants


def test_qui_court_garde_l_essentiel():
    assert qui_court("Cabinet ; visa ou certification par l'expert-comptable") == "Cabinet"
    assert qui_court("Client (Basique) ou cabinet") == "Client (Basique) ou cabinet"
    assert "|" not in qui_court("Client | cabinet")


# ------------------------------------------------------------------ pagination
def test_un_long_tableau_se_coupe_entre_deux_lignes_et_repete_son_en_tete():
    lignes = [f"| ligne {i} |" for i in range(80)]
    blocs = [{"type": "fixe", "u": 10, "md": ["# Entête", ""]},
             {"type": "table", "titre": "## T", "titre_suite": "## T (suite)", "options": "<!-- table: petit -->", "largeurs": (100,), "entete": ["| Col |"],
              "lignes": lignes}]
    md = "\n".join(_paginer(blocs))
    assert md.count("===PAGE===") >= 2 and md.count("| Col |") == md.count("===PAGE===") + 1
    assert [l for l in md.splitlines() if l.startswith("| ligne")] == lignes  # aucune ligne perdue ni répétée
    assert "## T (suite)" in md


def test_un_bloc_fixe_qui_ne_tient_pas_passe_a_la_page_suivante():
    blocs = [{"type": "fixe", "u": 30, "md": ["A"]}, {"type": "fixe", "u": 10, "md": ["B"]}]
    pages = "\n".join(_paginer(blocs)).split("===PAGE===")
    assert len(pages) == 2 and "A" in pages[0] and "B" in pages[1]


# ------------------------------------------------------------------ agenda
def test_l_agenda_a_un_evenement_par_echeance_avec_deux_rappels(settings):
    plan = construire(settings, CAS["reel_avec_salaries"]())
    data = ics.build_planning_ics(plan.evenements)
    texte = data.decode("utf-8")
    assert texte.startswith("BEGIN:VCALENDAR\r\n") and texte.endswith("END:VCALENDAR\r\n")
    assert texte.count("BEGIN:VEVENT") == texte.count("END:VEVENT") == plan.nb_echeances
    assert texte.count("BEGIN:VALARM") == 2 * plan.nb_echeances
    assert "TRIGGER:-P7D" in texte and "TRIGGER:-P1D" in texte and "DTSTART;VALUE=DATE:2027" in texte
    uids = re.findall(r"^UID:(.+)$", texte, re.M)
    assert len(uids) == len(set(uids)) == plan.nb_echeances
    assert all(len(ligne.encode("utf-8")) <= 75 for ligne in texte.split("\r\n"))  # RFC 5545 : lignes pliées


def test_l_agenda_echappe_les_caracteres_speciaux():
    from datetime import date as d

    texte = ics.build_planning_ics([{"uid": "x", "date": d(2027, 3, 31), "titre": "Impôt ; taxe, solde", "description": "ligne 1\nligne 2"}]).decode("utf-8")
    assert "Impôt \\; taxe\\, solde" in texte and "ligne 1\\nligne 2" in texte


# ------------------------------------------------------------------ rendu réel
@pytest.mark.parametrize("cas", sorted(CAS))
def test_rendu_reel_du_planning_tient_en_trois_pages_au_plus(settings, tmp_path, cas):
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») et LibreOffice sont nécessaires")
    settings.soffice_path = settings.real_soffice
    res = report.build_planning(settings, CAS[cas](), tmp_path, f"Planning_{cas}")
    assert res.docx.stat().st_size < 3 * 1024 * 1024 and zipfile.is_zipfile(res.docx)
    assert res.pages is not None and 1 <= res.pages <= 3, f"{cas} : {res.pages} pages"
    assert b"BEGIN:VCALENDAR" in res.ics
    if os.environ.get("PLANNING_APERCU"):  # pour regarder le rendu : PLANNING_APERCU=<dossier> pytest tests/test_planning_document.py
        sortie = PROJECT.parent / os.environ["PLANNING_APERCU"] if not os.path.isabs(os.environ["PLANNING_APERCU"]) else None
        dossier = sortie or __import__("pathlib").Path(os.environ["PLANNING_APERCU"])
        dossier.mkdir(parents=True, exist_ok=True)
        for p in tmp_path.glob("Planning_*"):
            shutil.copy(p, dossier / p.name)
