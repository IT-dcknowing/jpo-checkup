"""Mise en page « Le Dossier sur mesure » du rapport Word : polices embarquées, jauges, fond de page, 6 pages sur les exemples du dépôt."""
from __future__ import annotations

import copy
import json
import re
import zipfile

import pytest
from app import redaction_360, report
from app.schemas import OBLIGATIONS_CODES
from tests.conftest import PROJECT
from tests.test_rapport_6_pages import _outils, donnees, pages, rediger

WORD = PROJECT / "word"
FAMILLES = ("Sora ExtraBold", "Plus Jakarta Sans", "Plus Jakarta Sans Bold", "JetBrains Mono", "JetBrains Mono Bold", "Caveat SemiBold",
            "Caveat Bold", "Mrs Saint Delafield", "Poppins Black")
TAILLE_MAX_DOCX = 3 * 1024 * 1024
EXEMPLE_C = PROJECT / "exemples" / "entree_Client_C_donnees_manquantes.json"


# ------------------------------------------------------------------ polices et fichiers lus à l'exécution
def test_les_polices_du_rapport_et_leur_licence_sont_dans_le_depot():
    fichiers = {p.name for p in (WORD / "fonts").glob("*.ttf")}
    assert {"Sora-ExtraBold.ttf", "PlusJakartaSans-Regular.ttf", "PlusJakartaSans-Bold.ttf", "JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf",
            "Caveat-SemiBold.ttf", "Caveat-Bold.ttf", "MrsSaintDelafield-Regular.ttf", "Poppins-Black.ttf"} <= fichiers
    licence = (WORD / "fonts" / "LICENCE-OFL.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE" in licence and all(nom in licence for nom in ("Sora", "Plus Jakarta Sans", "JetBrains Mono", "Caveat", "Poppins", "Mrs Saint Delafield"))
    assert (WORD / "logo_rapport.png").stat().st_size < 100_000


def test_la_fonction_vercel_embarque_les_fichiers_lus_au_rendu():
    config = json.loads((PROJECT / "vercel.json").read_text(encoding="utf-8"))["functions"]["api/docx.js"]["includeFiles"]
    assert "fonts/**" in config and "logo_rapport.png" in config
    lu = "".join((WORD / f).read_text(encoding="utf-8") for f in ("charte.js", "dessins.js", "md_vers_word.js"))
    assert "logo_rapport.png" in lu and "logo.png\"" not in lu  # le rendu ne lit que le logo allégé, qui est dans includeFiles
    dependances = json.loads((PROJECT / "package.json").read_text(encoding="utf-8"))["dependencies"]
    assert {"docx", "jszip", "@resvg/resvg-js"} <= set(dependances)  # tout ce que md_vers_word.js importe est déclaré


# ------------------------------------------------------------------ jauges : positions calculées, valeurs identiques à l'annexe
def test_position_sur_la_barre_est_bornee_et_vide_si_la_valeur_manque():
    p = redaction_360.position
    assert (p(10, 0, 20), p(-5, 0, 20), p(99, 0, 20), p(None, 0, 20)) == ("50", "0", "100", "")


def test_positions_jauge_de_la_tresorerie_autour_de_zero():
    f = redaction_360.positions_jauge
    assert f("tresorerie_nette", 0, 0, 100_000_000) == ("50", "50")
    assert f("tresorerie_nette", -3_750_000, 0, 100_000_000) == ("25", "50")
    assert f("tresorerie_nette", 5, 0, None) == ("", "50")  # sans chiffre d'affaires, pas de curseur inventé
    assert f("delai_clients", 77, 60, 0) == ("64", "50")


def test_repere_du_cabinet_en_mots():
    ref = redaction_360.referentiel()
    assert redaction_360.repere_mot(ref["delai_clients"]) == "repère 60 jours au plus"
    assert redaction_360.repere_mot(ref["delai_fournisseurs"]) == "repère 45 jours au moins"
    assert redaction_360.repere_mot(ref["tresorerie_nette"]) == "repère au-dessus de zéro"


def test_les_jauges_de_la_page_2_reprennent_les_valeurs_de_l_annexe(settings):
    md, _ = rediger(settings, donnees())
    p2, p6 = pages(md)[1], pages(md)[5]
    bloc = re.search(r"```jauges\n(.*?)\n```", p2, re.S).group(1).splitlines()
    assert len(bloc) == 8
    for ligne in bloc:
        libelle, valeur, pos_valeur, pos_repere, detail = [x.strip() for x in ligne.split("|")]
        assert 0 <= int(pos_valeur) <= 100 and 0 <= int(pos_repere) <= 100 and "repère" in detail
        assert valeur in p6, f"{libelle} : {valeur} absent de l'annexe"  # aucun chiffre ne change d'une page à l'autre


def test_ruban_de_100_f_somme_a_100(settings):
    p2 = pages(rediger(settings, donnees())[0])[1]
    valeurs = [float(m) for m in re.findall(r"^[^|\n:]+ \| ([\d.]+) \| #[0-9A-F]{6}$", p2, re.M)]
    assert len(valeurs) >= 3 and abs(sum(valeurs) - 100) < 0.6


# ------------------------------------------------------------------ le .docx produit (Node requis)
@pytest.fixture
def docx_du_cas_type(settings, tmp_path):
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») est nécessaire")
    md = tmp_path / "cas.md"
    md.write_text(rediger(settings, donnees())[0], encoding="utf-8")
    sortie = tmp_path / "cas.docx"
    report._render_docx(settings, md, sortie)
    return sortie


def test_docx_embarque_les_polices_et_se_replie_sur_arial(docx_du_cas_type):
    with zipfile.ZipFile(docx_du_cas_type) as z:
        noms = z.namelist()
        settings_xml = z.read("word/settings.xml").decode("utf-8")
        table = z.read("word/fontTable.xml").decode("utf-8")
        document = z.read("word/document.xml").decode("utf-8")
    assert not any(n.endswith("/") for n in noms)  # pas d'entrées de dossier (refusées par certains Word)
    assert len([n for n in noms if n.startswith("word/fonts/") and n.endswith(".odttf")]) == len(FAMILLES)
    assert "<w:embedTrueTypeFonts/>" in settings_xml
    for famille in FAMILLES:
        assert re.search(rf'<w:font w:name="{famille}"><w:altName w:val="Arial"/>', table), famille
    utilisees = set(re.findall(r'w:rFonts w:ascii="([^"]+)"', document))
    assert utilisees - set(FAMILLES) <= {"Segoe UI Symbol"}  # seules les coches ✓ ✗ □ ↓ passent par une police de symboles


def test_docx_fond_de_page_entete_et_pied_de_page(docx_du_cas_type):
    with zipfile.ZipFile(docx_du_cas_type) as z:
        entetes = [n for n in z.namelist() if re.fullmatch(r"word/header\d+\.xml", n)]
        pieds = [n for n in z.namelist() if re.fullmatch(r"word/footer\d+\.xml", n)]
        assert len(entetes) == 2 and len(pieds) == 6  # page 1, puis pages 2 à 6 ; un pied par page
        for n in entetes:
            xml = z.read(n).decode("utf-8")
            assert 'behindDoc="1"' in xml and xml.count("<wp:anchor") == 1 and "<w:drawing>" in xml  # papier millimétré + ruban derrière le texte
        for n in pieds:
            xml = z.read(n).decode("utf-8")
            assert "The bespoke partner" in xml and "PAGE" in xml and "NUMPAGES" in xml
        assert sum(1 for n in z.namelist() if n.startswith("word/media/")) >= 12  # fond, logo, jauges, couture, ruban, tampon
        document = z.read("word/document.xml").decode("utf-8")
    assert document.count("<w:sectPr") == 6
    texte = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", document))
    for fragment in ("Mesuré par", "conditionne", "Vous repartez avec", "BON POUR ACCORD", "À mettre de côté", "Votre budget minimum 2027"):
        assert fragment in texte  # tout le texte reste du texte Word modifiable


def test_docx_reste_leger(docx_du_cas_type):
    assert docx_du_cas_type.stat().st_size < TAILLE_MAX_DOCX


# ------------------------------------------------------------------ rendu réel : 6 pages sur les exemples du dépôt
def _donnees_exemple(nom: str) -> dict:
    if nom == "client_c":
        d = json.loads(EXEMPLE_C.read_text(encoding="utf-8"))
        d["formulaire"].update(donnees()["formulaire"])
        d["formulaire"].update({"mode_donnees": "mixte", "avis_donne": True})
        return d
    d = donnees()
    if nom == "perte":
        d["ia"]["compte_resultat"]["charges_personnel"]["valeur"] = 52_000_000
    elif nom == "pire":
        d["entreprise"]["effectif"] = 40
        d["formulaire"].update({"obligations": {c: "PAS_FAIT" for c in OBLIGATIONS_CODES}, "activite": {"etablissements": 3, "classee": True, "import_export": True}})
        d["ia"]["conformite"]["dgi"]["statut"] = d["ia"]["conformite"]["cnps"]["statut"] = "EN_RETARD"
    return d


@pytest.mark.parametrize("nom", ["client_c", "perte"])
def test_rendu_reel_six_pages_sur_les_autres_exemples(settings, tmp_path, nom):
    if not _outils(settings):
        pytest.skip("Node (avec « npm install ») et LibreOffice sont nécessaires")
    settings.soffice_path = settings.real_soffice
    res = report.build_report(settings, copy.deepcopy(_donnees_exemple(nom)), tmp_path, f"Diagnostic_{nom}")
    assert res.pages == 6 and res.pdf and res.pdf.exists()
    assert res.docx.stat().st_size < TAILLE_MAX_DOCX
