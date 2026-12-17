"""Courriers d'honoraires établis : lecture des courriers Word, recherche par nom, rattachement des dossiers d'anciens clients,
routes des conseillers et du visiteur, droits, page 5 du rapport, purge. Tous les courriers sont FICTIFS (noms et montants inventés,
fabriqués en mémoire) : les vrais courriers contiennent des tarifs de clients et ne sont jamais dans le dépôt."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

import pytest
from app import chartes_etablies as ch
from app.chartes_etablies import CourrierIllisible, lire_courrier, normaliser_nom, rechercher
from test_api import ADMIN, CSV, admin_headers, auth, client, deposer_fichier, tok, traiter  # noqa: F401 (fixtures)
from test_formulaire_360 import SAISIE, post

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
COUPON = ("☐ J'accepte la proposition d'honoraires ci-dessus", "☐ Je souhaite un entretien avant de répondre")
COUPON_B = ("☐ Je retiens la formule A", "☐ Je retiens la formule B", "☐ Je souhaite un entretien avant de répondre")
MONTANT_VISIBLE = re.compile(r"\d{2,3}[\s  ]?\d{3}")  # un montant en francs : jamais dans une alerte ni dans un journal


# ------------------------------------------------------------------ courriers fictifs fabriqués en mémoire
def _p(texte: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(texte)}</w:t></w:r></w:p>'


def _tableau(lignes: list[list[str]]) -> str:
    rows = "".join("<w:tr>" + "".join(f"<w:tc>{_p(c)}</w:tc>" for c in cellules) + "</w:tr>" for cellules in lignes)
    return f"<w:tbl>{rows}</w:tbl>"


def fabriquer_docx(*elements, fichiers_en_plus: dict[str, bytes] | None = None, xml_avant: str = "") -> bytes:
    """Document Word minimal : un élément est un texte (paragraphe) ou une liste de lignes (tableau, lignes = listes de cellules)."""
    corps = "".join(_tableau(e) if isinstance(e, list) else _p(e) for e in elements)
    fichiers = {"[Content_Types].xml": b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
                "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?>{xml_avant}<w:document {NS}><w:body>{corps}</w:body></w:document>'.encode(),
                **(fichiers_en_plus or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, data in fichiers.items():
            z.writestr(zipfile.ZipInfo(nom, date_time=(2026, 12, 16, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)  # octets identiques à chaque appel
    return out.getvalue()


def montant(x: int) -> str:
    return f"{x:,}".replace(",", " ") + " F CFA"  # espace fine insécable, comme dans les vrais courriers


def courrier(numero: int = 901, nom: str = "SOCIETE EXEMPLE", genre: str = "HAUSSE", attention: str = "Monsieur Exemple", actuel: int = 111_000,
             nouveau: int = 133_000, socle: str = "10 000 F CFA (offert d'avril à juin 2027)", effet: str = "1er avril 2027",
             effet_final: str | None = None, coupon: tuple[str, ...] = COUPON, **_) -> bytes:
    """Courrier fictif aux quatre formes des vrais courriers : HAUSSE, MAINTIEN, PROPOSITION et FORMULES (deux formules A / B)."""
    ref = f"Réf. : DCK/HON-2027/n°{numero:03d}"
    entete = ["Abidjan, le 16 décembre 2026", nom, f"À l'attention de {attention}" if attention else "À l'attention de la Direction", "Abidjan", ref]
    fin = [f"Les nouveaux honoraires prendront effet le {effet_final or effet}.", "Merci de nous retourner le coupon, réponse au plus tard le 15 janvier 2027.",
           f"COUPON-RÉPONSE — {nom} — {ref} — à retourner avant le 15 janvier 2027", *coupon]
    if genre == "FORMULES":
        prose = ["Objet : Vos honoraires 2027, deux formules au choix",
                 f"Jusqu'ici, notre honoraire de {montant(80_000)} par mois couvrait votre dossier.",
                 f"À titre d'information, la formule complète d'un confrère coûte {montant(150_000)} par mois.",
                 "Le socle applications est facturé 10 000 F CFA par mois. Les trois premiers mois de ce socle vous sont offerts : sa facturation ne débutera qu'en juillet 2027."]
        tableau = [["Formule", "Contenu", "Honoraire mensuel"], ["A — Périmètre limité", "Tenue et déclarations", montant(91_000)],
                   ["B — Périmètre complet", "Tenue, paie et conseil", montant(147_000)]]
        return fabriquer_docx(*entete, *prose, tableau, *fin)
    objet = "Objet : Proposition d'honoraires 2027" if genre == "PROPOSITION" else "Objet : Évolution de vos honoraires 2027"
    lignes = [["Désignation", "Montant"]]
    if genre == "HAUSSE":
        lignes += [["Honoraire mensuel actuel", montant(actuel)], [f"Honoraire mensuel à compter du {effet}", montant(nouveau)]]
    elif genre == "MAINTIEN":
        lignes += [["Honoraire mensuel maintenu en 2027", montant(nouveau)]]
    else:
        lignes += [[f"Honoraire mensuel proposé à compter du {effet}", montant(nouveau)]]
    if socle:
        lignes.append(["Socle applications (ComptaFlow, SellFlow, RH Flow)", socle])
    return fabriquer_docx(*entete, objet, "Nous vous écrivons à propos de vos honoraires.", lignes, *fin)


# ------------------------------------------------------------------ lecture d'un courrier
def test_lecture_courrier_hausse():
    c = lire_courrier(courrier(), "DCK_exemple.docx")
    assert (c["reference"], c["numero"], c["raison_sociale"], c["attention"]) == ("DCK/HON-2027/n°901", 901, "SOCIETE EXEMPLE", "Monsieur Exemple")
    assert (c["type_courrier"], c["honoraire_actuel"], c["honoraire_2027"], c["formules"]) == ("HAUSSE", 111_000, 133_000, None)
    assert (c["date_effet"], c["date_reponse"], c["socle"], c["objet"]) == ("2027-04-01", "2027-01-15", "OFFERT", "Évolution de vos honoraires 2027")
    assert c["coupon"] == [{"code": "accepte", "libelle": "J'accepte la proposition d'honoraires ci-dessus"},
                           {"code": "entretien", "libelle": "Je souhaite un entretien avant de répondre"}]
    assert c["alertes"] == [] and c["nom_normalise"] == "societe exemple" and c["nom_fichier"] == "DCK_exemple.docx"


def test_lecture_courrier_a_la_direction_sans_destinataire_nomme():
    assert lire_courrier(courrier(attention=""), "c.docx")["attention"] is None


def test_lecture_courrier_deux_formules_et_actuel_seulement_dans_le_texte():
    c = lire_courrier(courrier(genre="FORMULES", coupon=COUPON_B), "c.docx")
    assert c["type_courrier"] == "FORMULES" and c["honoraire_2027"] is None
    assert c["formules"] == [{"code": "A", "libelle": "Périmètre limité", "montant": 91_000}, {"code": "B", "libelle": "Périmètre complet", "montant": 147_000}]
    assert c["honoraire_actuel"] == 80_000 and c["socle"] == "OFFERT"
    assert [x["code"] for x in c["coupon"]] == ["formule_a", "formule_b", "entretien"]
    assert any("repris du texte" in a for a in c["alertes"]) and any("titre d'information" in a for a in c["alertes"])
    assert any("texte du courrier" in a for a in c["alertes"])  # socle lu dans la prose


def test_lecture_courrier_maintenu_sans_ligne_actuelle():
    c = lire_courrier(courrier(genre="MAINTIEN", nouveau=111_000), "c.docx")
    assert c["type_courrier"] == "MAINTIEN" and c["honoraire_actuel"] == c["honoraire_2027"] == 111_000
    assert any("repris de l'honoraire maintenu" in a for a in c["alertes"])


def test_lecture_courrier_propose_sans_honoraire_actuel():
    c = lire_courrier(courrier(genre="PROPOSITION"), "c.docx")
    assert c["type_courrier"] == "PROPOSITION" and c["honoraire_actuel"] is None and c["honoraire_2027"] == 133_000
    assert any("aucun honoraire actuel" in a for a in c["alertes"])


def test_lecture_courrier_deux_dates_d_effet_contradictoires_est_signalee():
    c = lire_courrier(courrier(effet="1er juillet 2027", effet_final="1er avril 2027"), "c.docx")
    assert c["date_effet"] == "2027-07-01"  # la date de la ligne d'honoraire est retenue, jamais devinée
    assert any("Deux dates d'effet" in a for a in c["alertes"])


def test_lecture_courrier_socle_inclus_ou_absent():
    assert lire_courrier(courrier(socle="Inclus"), "c.docx")["socle"] == "INCLUS"
    assert lire_courrier(courrier(socle=""), "c.docx")["socle"] == "NON_PRECISE"


def test_lecture_courrier_aucune_alerte_ne_contient_un_montant():
    for genre in ("HAUSSE", "MAINTIEN", "PROPOSITION", "FORMULES"):
        for alerte in lire_courrier(courrier(genre=genre, effet="1er juillet 2027", effet_final="1er avril 2027"), "c.docx")["alertes"]:
            assert not MONTANT_VISIBLE.search(alerte), alerte


def test_lecture_courrier_refuse_ce_qui_n_est_pas_un_courrier():
    with pytest.raises(CourrierIllisible):
        lire_courrier(b"ceci n'est pas un zip", "x.docx")
    with pytest.raises(CourrierIllisible, match="référence"):
        lire_courrier(fabriquer_docx("Abidjan, le 16 décembre 2026", "Une lettre quelconque"), "x.docx")
    with pytest.raises(CourrierIllisible, match="déclaration"):  # entités XML : refusées avant tout traitement
        lire_courrier(fabriquer_docx("Réf. : DCK/HON-2027/n°901", xml_avant='<!DOCTYPE d [<!ENTITY x "y">]>'), "x.docx")


# ------------------------------------------------------------------ noms et recherche (noms inventés qui reproduisent les risques réels)
def catalogue_fictif(*noms: str) -> list[dict]:
    return [{"id": f"id-{i}", "reference": f"DCK/HON-2027/n°{900 + i}", "raison_sociale": n} for i, n in enumerate(noms, 1)]


def trouves(nom: str, *catalogue: str) -> list[str]:
    return [r["raison_sociale"] for r in rechercher(nom, catalogue_fictif(*catalogue))]


@pytest.mark.parametrize("a,b", [("K & Z VENTURE", "KZ VENTURE"), ("K.Z Venture", "KZ VENTURE"), ("Boutique Démo S.A.R.L.", "BOUTIQUE DEMO"),
                                 ("L'Atelier  Modèle - SARL", "ATELIER MODELE")])
def test_normalisation_des_noms(a, b):
    assert normaliser_nom(a) == normaliser_nom(b)


def test_deux_societes_d_un_meme_groupe_ne_se_confondent_pas():
    cat = ("X HOME", "X CONSTRUCTION")
    assert trouves("X HOME SARL", *cat) == ["X HOME"] and trouves("x construction", *cat) == ["X CONSTRUCTION"]
    assert sorted(trouves("X", *cat)) == ["X CONSTRUCTION", "X HOME"]  # le nom du groupe seul : le collaborateur départage


def test_une_lettre_d_ecart_ne_suffit_pas_entre_deux_societes():
    assert trouves("FAR SALON", "FOR HOMME") == [] and trouves("FOR HOMME", "FAR SALON") == []


def test_le_mot_group_ne_rapproche_pas_deux_societes():
    assert trouves("ORKA GROUP", "VELTRA GROUP") == [] and trouves("VELTRA GROUP", "ORKA GROUP") == []
    assert trouves("Orka Group SARL", "ORKA GROUP", "VELTRA GROUP") == ["ORKA GROUP"]


def test_deux_mots_proches_ne_sont_pas_une_faute_de_frappe():
    assert trouves("LA VOLTIQUE SAS", "OVTIQUE MEDIAS CI") == [] and trouves("Ovtique Medias", "LA VOLTIQUE SAS") == []
    assert trouves("Voltque", "LA VOLTIQUE SAS") == ["LA VOLTIQUE SAS"]  # une seule lettre en moins : une faute


def test_deux_noms_voisins_par_le_sens_ne_se_confondent_pas():
    assert trouves("OVTICO DIGITAL", "OVTIQUE MEDIAS") == [] and trouves("OVTIQUE MEDIAS", "OVTICO DIGITAL") == []


def test_a_et_i_pointes_ou_separes_retrouvent_la_meme_societe():
    for tape in ("K & Z VENTURE", "K.Z VENTURE", "k z venture", "KZ-Venture", "kz venture sarl"):
        assert trouves(tape, "KZ VENTURE", "BOUTIQUE DEMO") == ["KZ VENTURE"], tape
    assert trouves("KZ VENTURE", "K.Z Venture") == ["K.Z Venture"]


def test_sigle_entre_parentheses_garde_comme_alias():
    cat = ("INSTITUT EXEMPLE HORIZON (SIH)", "ATELIER MODELE")
    assert trouves("SIH", *cat) == ["INSTITUT EXEMPLE HORIZON (SIH)"]
    assert trouves("Institut Exemple Horizon", *cat) == ["INSTITUT EXEMPLE HORIZON (SIH)"]
    assert trouves("Institut Exemple Horizon (SIH)", *cat) == ["INSTITUT EXEMPLE HORIZON (SIH)"]


def test_un_mot_generique_seul_ne_trouve_rien():
    assert trouves("GROUP", "ORKA GROUP", "VELTRA GROUP") == [] and trouves("Société", "SOCIETE EXEMPLE") == []
    assert trouves("SARL", "SOCIETE EXEMPLE SARL") == [] and trouves("", "SOCIETE EXEMPLE") == []


def test_formes_juridiques_casse_et_accents_sont_ignores():
    assert trouves("boutique démo sas", "BOUTIQUE DEMO SARL") == ["BOUTIQUE DEMO SARL"]
    assert trouves("ETS Boutique Demo", "BOUTIQUE DEMO SARL") == ["BOUTIQUE DEMO SARL"]


def test_une_faute_de_frappe_est_toleree_sur_un_mot_long():
    assert trouves("Boutque Demo", "BOUTIQUE DEMO", "ATELIER MODELE") == ["BOUTIQUE DEMO"]
    assert trouves("Atelir Modele", "BOUTIQUE DEMO", "ATELIER MODELE") == ["ATELIER MODELE"]


def test_candidats_tries_trois_au_plus_et_seuil():
    cat = catalogue_fictif(*(f"DEMO ALPHA {x}" for x in ("UN", "DEUX", "TROIS", "QUATRE")))
    r = rechercher("DEMO ALPHA", cat)
    assert len(r) == 3 and [x["score"] for x in r] == sorted((x["score"] for x in r), reverse=True)
    assert all(0.6 <= x["score"] <= 1 for x in r) and set(r[0]) == {"id", "reference", "raison_sociale", "score"}
    assert rechercher("DEMO ALPHA", cat, seuil=1.01) == []


# ------------------------------------------------------------------ aides des routes
@pytest.fixture
def h(client):
    return admin_headers(client)


@pytest.fixture
def lecture(client, settings):
    settings.admin_accounts["lecture@dc-knowing.ci"] = {"secret": "mdp-lecture-seule", "totp": "", "role": "lecture"}
    r = client.post("/api/admin/login", json={"email": "lecture@dc-knowing.ci", "password": "mdp-lecture-seule"})
    client.cookies.clear()
    return auth(r.cookies["ck_admin"])


def importer(client, h, *courriers: tuple[str, bytes]):
    return client.post("/api/admin/chartes/import", files=[("fichiers", (nom, data, DOCX)) for nom, data in courriers], headers=h)


def charger(client, h, *numeros: int) -> dict[int, str]:
    """Importe des courriers fictifs (901 SOCIETE EXEMPLE, 902 BOUTIQUE DEMO, 903 ATELIER MODELE) ; renvoie numéro -> identifiant."""
    noms = {901: "SOCIETE EXEMPLE", 902: "BOUTIQUE DEMO", 903: "ATELIER MODELE"}
    r = importer(client, h, *((f"c{n}.docx", courrier(n, noms[n])) for n in numeros))
    assert r.status_code == 200, r.text
    return {c["numero"]: c["id"] for c in client.get("/api/admin/chartes", headers=h).json()["chartes"]}


def courrier_de(client, h, charte_id: str, **valeurs):
    r = client.patch(f"/api/admin/chartes/{charte_id}", json=valeurs, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def ancien_client(client, tok, avec_chiffres: bool = True, **over):
    """Dépôt d'un ancien client (courrier d'honoraires) : identifiant du dossier."""
    corps = {"type_client": "ACTUEL", "raison_sociale": "Société Exemple SARL", **({"saisie_manuelle": SAISIE} if avec_chiffres else {}), **over}
    r = post(client, tok, **corps)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def ligne(client, job):
    return next(r for r in client.sb.tables["rapports"] if r["id"] == job)


def charte_de(client, job):
    return next((r for r in client.sb.tables["chartes_honoraires"] if r["rapport_id"] == job), None)


def vue(client, h, job):
    r = client.get(f"/api/admin/diagnostics/{job}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def decider(client, h, job, **corps):
    return client.put(f"/api/admin/diagnostics/{job}/charte", json=corps, headers=h)


def envoyer(client, h, job):
    return client.post(f"/api/admin/diagnostics/{job}/valider-envoi", headers=h)


def pret_a_valider(client, tok, h, **over) -> str:
    """Dossier d'ancien client traité jusqu'au rapport prêt, en attente de la validation d'un collaborateur."""
    job = ancien_client(client, tok, **over)
    traiter(client, tok, job)
    assert vue(client, h, job)["statut"] == "A_VALIDER"
    return job


# ------------------------------------------------------------------ import et catalogue
def test_import_cree_met_a_jour_et_range_le_fichier(client, h):
    r = importer(client, h, ("c901.docx", courrier(901)), ("c902.docx", courrier(902, "BOUTIQUE DEMO", genre="MAINTIEN", nouveau=111_000)))
    assert r.status_code == 200, r.text
    corps = r.json()
    assert [(i["reference"], i["raison_sociale"], i["statut"]) for i in corps["importes"]] == [
        ("DCK/HON-2027/n°901", "SOCIETE EXEMPLE", "cree"), ("DCK/HON-2027/n°902", "BOUTIQUE DEMO", "cree")]
    assert corps["importes"][0]["alertes"] == [] and corps["importes"][1]["alertes"] and corps["ignores"] == []
    assert set(client.sb.storage["rapports"]) == {"chartes/901-societe-exemple.docx", "chartes/902-boutique-demo.docx"}
    liste = client.get("/api/admin/chartes", headers=h).json()["chartes"]
    assert [c["numero"] for c in liste] == [901, 902]
    premier = liste[0]
    assert {"id", "reference", "numero", "raison_sociale", "attention", "objet", "type_courrier", "honoraire_actuel", "honoraire_2027", "formules",
            "date_effet", "date_reponse", "socle", "coupon", "alertes", "ncc", "email", "nom_fichier", "dossiers"} <= set(premier)
    assert premier["honoraire_2027"] == 133_000 and premier["ncc"] is None and premier["email"] is None and premier["dossiers"] == []
    # second import : mise à jour, rien en double ; le NCC et l'e-mail saisis par un conseiller sont conservés
    courrier_de(client, h, premier["id"], ncc="1234567A", email="Direction@Exemple.ci")
    r = importer(client, h, ("c901.docx", courrier(901, nouveau=140_000)))
    assert [i["statut"] for i in r.json()["importes"]] == ["mis_a_jour"]
    liste = client.get("/api/admin/chartes", headers=h).json()["chartes"]
    assert len(liste) == 2 and liste[0]["honoraire_2027"] == 140_000 and liste[0]["ncc"] == "1234567A" and liste[0]["email"] == "direction@exemple.ci"


def test_import_zip_de_courriers_et_fichiers_ignores(client, h):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("dossier/DCK_c901.docx", courrier(901))
        z.writestr("dossier/DCK_c902.docx", courrier(902, "BOUTIQUE DEMO"))
        z.writestr("dossier/notes.txt", b"pas un courrier")
        z.writestr("dossier/~$DCK_c901.docx", b"fichier temporaire de Word")
    r = client.post("/api/admin/chartes/import", headers=h, files=[
        ("fichiers", ("courriers.zip", archive.getvalue(), "application/zip")), ("fichiers", ("lettre.docx", fabriquer_docx("Une lettre"), DOCX)),
        ("fichiers", ("tableau.xlsx", b"PK", "application/vnd.ms-excel"))])
    assert r.status_code == 200, r.text
    assert sorted(i["reference"] for i in r.json()["importes"]) == ["DCK/HON-2027/n°901", "DCK/HON-2027/n°902"]
    motifs = {i["nom"]: i["motif"] for i in r.json()["ignores"]}
    assert set(motifs) == {"notes.txt", "lettre.docx", "tableau.xlsx"} and "référence" in motifs["lettre.docx"]
    assert client.post("/api/admin/chartes/import", headers=h).status_code == 422  # rien envoyé


def test_import_refuse_un_courrier_avec_macros(client, h):
    avec_macros = fabriquer_docx("Réf. : DCK/HON-2027/n°901", fichiers_en_plus={"word/vbaProject.bin": b"\x00macro"})
    r = importer(client, h, ("c901.docx", avec_macros), ("c902.docx", courrier(902, "BOUTIQUE DEMO")))
    assert r.status_code == 200 and [i["reference"] for i in r.json()["importes"]] == ["DCK/HON-2027/n°902"]
    assert "macros" in r.json()["ignores"][0]["motif"]
    modele_distant = fabriquer_docx("Réf. : DCK/HON-2027/n°903", fichiers_en_plus={
        "word/_rels/settings.xml.rels": b'<Relationships><Relationship Type="x/attachedTemplate" Target="http://exemple.test/m.dotm" TargetMode="External"/></Relationships>'})
    assert "modèle distant" in importer(client, h, ("c903.docx", modele_distant)).json()["ignores"][0]["motif"]


def test_import_et_modification_reservees_aux_conseillers(client, h, lecture):
    ids = charger(client, h, 901)
    assert importer(client, lecture, ("c901.docx", courrier(901))).status_code == 403
    assert client.patch(f"/api/admin/chartes/{ids[901]}", json={"ncc": "1234567A"}, headers=lecture).status_code == 403
    assert client.get("/api/admin/chartes", headers=lecture).status_code == 200  # la lecture reste permise
    assert client.get(f"/api/admin/chartes/{ids[901]}/fichier", headers=lecture).status_code == 200
    client.cookies.clear()
    assert client.get("/api/admin/chartes").status_code == 401 and client.post("/api/admin/chartes/import").status_code == 401
    assert client.get(f"/api/admin/chartes/{ids[901]}/fichier", headers=auth("jeton-bidon")).status_code == 401


def test_modification_du_ncc_et_de_l_email(client, h):
    cid = charger(client, h, 901)[901]
    assert courrier_de(client, h, cid, ncc="123 456-7a")["ncc"] == "1234567A"
    assert courrier_de(client, h, cid, email="  Direction@Exemple.CI ")["email"] == "direction@exemple.ci"
    assert courrier_de(client, h, cid, ncc=None, email="")["ncc"] is None
    for corps in ({"ncc": "12345"}, {"ncc": "ABCDEFGH"}, {"email": "pas-un-mail"}, {}, {"autre": 1}):
        assert client.patch(f"/api/admin/chartes/{cid}", json=corps, headers=h).status_code == 422, corps
    assert client.patch("/api/admin/chartes/pas-un-uuid", json={"ncc": "1234567A"}, headers=h).status_code == 404
    assert client.patch("/api/admin/chartes/00000000-0000-0000-0000-000000000000", json={"ncc": "1234567A"}, headers=h).status_code == 404
    assert any(a["action"].startswith("modification_charte : DCK/HON-2027/n°901") for a in client.sb.tables["audit_logs"])


def test_telechargement_du_courrier_du_catalogue(client, h):
    cid = charger(client, h, 901)[901]
    r = client.get(f"/api/admin/chartes/{cid}/fichier", headers=h)
    assert r.status_code == 200 and r.content == courrier(901, "SOCIETE EXEMPLE") and r.headers["content-type"] == DOCX
    assert 'filename="c901.docx"' in r.headers["content-disposition"]
    assert client.get("/api/admin/chartes/00000000-0000-0000-0000-000000000000/fichier", headers=h).status_code == 404


def test_audit_de_l_import_sans_contenu_ni_montant(client, h):
    charger(client, h, 901)
    actions = [a["action"] for a in client.sb.tables["audit_logs"]]
    assert "import_charte : DCK/HON-2027/n°901 (cree)" in actions
    assert not any(MONTANT_VISIBLE.search(a) for a in actions)


# ------------------------------------------------------------------ rattachement d'un dossier à son courrier
def test_email_identique_confirme_tout_seul(client, tok, h):
    cid = charger(client, h, 901, 902)[901]
    courrier_de(client, h, cid, email="direction@exemple.ci")
    job = ancien_client(client, tok)
    ligne_c = charte_de(client, job)
    assert (ligne_c["statut"], ligne_c["methode"], ligne_c["score"], ligne_c["catalogue_id"]) == ("CONFIRMEE", "EMAIL", 1.0, cid)
    charte = vue(client, h, job)["charte"]
    assert charte["ancien_client"] and charte["statut"] == "CONFIRMEE" and charte["methode"] == "EMAIL" and charte["reference"] == "DCK/HON-2027/n°901"
    assert charte["attention"] == "Monsieur Exemple"
    assert charte["honoraire_actuel"] == 111_000 and charte["honoraire_2027"] == 133_000 and charte["date_effet"] == "2027-04-01"
    assert [c["code"] for c in charte["coupon"]] == ["accepte", "entretien"] and charte["reponse"] is None and charte["alertes"] == []
    assert client.get("/api/admin/chartes", headers=h).json()["chartes"][0]["dossiers"] == [ligne(client, job)["reference"]]


def test_ncc_identique_ne_fait_que_suggerer(client, tok, h):
    cid = charger(client, h, 901, 902)[902]
    courrier_de(client, h, cid, ncc="1234567A")  # NCC du dépôt (FORM), nom très différent
    job = ancien_client(client, tok, raison_sociale="Une autre entreprise")
    c = charte_de(client, job)
    assert (c["statut"], c["methode"], c["score"], c["catalogue_id"]) == ("SUGGEREE", "NCC", 1.0, cid)
    assert vue(client, h, job)["charte"]["statut"] == "SUGGEREE"


def test_nom_proche_ne_fait_que_suggerer(client, tok, h):
    ids = charger(client, h, 901, 902, 903)
    job = ancien_client(client, tok, raison_sociale="Société Exemple")
    c = charte_de(client, job)
    assert (c["statut"], c["methode"], c["catalogue_id"]) == ("SUGGEREE", "NOM", ids[901])
    assert [x["reference"] for x in c["candidats"]] == ["DCK/HON-2027/n°901"] and 0.6 <= c["score"] <= 1
    assert vue(client, h, job)["charte"]["candidats"][0]["raison_sociale"] == "SOCIETE EXEMPLE"


def test_aucun_courrier_trouve_et_prospect(client, tok, h):
    charger(client, h, 902)
    job = ancien_client(client, tok, raison_sociale="Entreprise sans courrier")
    assert charte_de(client, job) is None
    assert vue(client, h, job)["charte"]["statut"] == "NON_TROUVEE" and vue(client, h, job)["charte"]["candidats"] == []
    prospect = post(client, tok, type_client="PROSPECT", saisie_manuelle=SAISIE).json()["job_id"]
    assert vue(client, h, prospect)["charte"] is None and charte_de(client, prospect) is None
    assert "validation_requise" not in ligne(client, prospect)["donnees"]  # le prospect garde l'envoi automatique


def test_ancien_client_exige_la_validation_des_le_depot(client, tok):
    for type_client in ("ACTUEL", "REACTIVER"):
        job = ancien_client(client, tok, type_client=type_client)
        assert ligne(client, job)["donnees"]["validation_requise"] is True


def test_rattachement_idempotent_et_une_seule_ligne(client, tok, h):
    charger(client, h, 901)
    job = ancien_client(client, tok, raison_sociale="Société Exemple")
    avant = charte_de(client, job)
    from app.db import Database
    db = Database(client.sb)
    for _ in range(3):
        ch.rattacher(db, db.get_job(job))
    assert len([r for r in client.sb.tables["chartes_honoraires"] if r["rapport_id"] == job]) == 1
    assert charte_de(client, job) == avant  # rien n'a bougé, pas même updated_at


def test_les_decisions_d_un_collaborateur_ne_sont_jamais_defaites(client, tok, h):
    ids = charger(client, h, 901, 902)
    job = ancien_client(client, tok, avec_chiffres=False, raison_sociale="Société Exemple")
    assert decider(client, h, job, action="confirmer", catalogue_id=ids[902]).status_code == 200
    courrier_de(client, h, ids[901], email="direction@exemple.ci")  # relance le rattachement : l'e-mail pointe un autre courrier
    importer(client, h, ("c901.docx", courrier(901)))
    c = charte_de(client, job)
    assert (c["statut"], c["methode"], c["catalogue_id"], c["confirme_par"]) == ("CONFIRMEE", "MANUEL", ids[902], ADMIN["email"])
    autre = ancien_client(client, tok, avec_chiffres=False, raison_sociale="Société Exemple")
    assert decider(client, h, autre, action="aucune").status_code == 200
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    assert charte_de(client, autre)["statut"] == "AUCUNE"


def test_import_apres_le_depot_relance_le_rattachement(client, tok, h):
    job = ancien_client(client, tok, raison_sociale="Société Exemple")
    assert charte_de(client, job) is None
    ids = charger(client, h, 901)
    assert charte_de(client, job)["statut"] == "SUGGEREE"
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    assert charte_de(client, job)["statut"] == "CONFIRMEE" and charte_de(client, job)["methode"] == "EMAIL"


def test_une_panne_du_rattachement_ne_fait_jamais_echouer_le_depot(client, tok, monkeypatch):
    def panne(*_a, **_k):
        raise RuntimeError("base indisponible")
    monkeypatch.setattr(ch, "rattacher", panne)
    r = post(client, tok, type_client="ACTUEL", saisie_manuelle=SAISIE)
    assert r.status_code == 202 and ligne(client, r.json()["job_id"])["donnees"]["validation_requise"] is True


# ------------------------------------------------------------------ décision du collaborateur
def test_confirmer_aucune_reinitialiser(client, tok, h):
    ids = charger(client, h, 901)
    job = ancien_client(client, tok, avec_chiffres=False, raison_sociale="Société Exemple")
    r = decider(client, h, job, action="confirmer", catalogue_id=ids[901])
    assert r.status_code == 200, r.text
    assert r.json()["charte"]["statut"] == "CONFIRMEE" and r.json()["charte"]["methode"] == "MANUEL"
    assert "courrier DCK/HON-2027/n°901 confirmé" in [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]
    assert client.get(f"/api/admin/diagnostics/{job}/charte/fichier", headers=h).content == courrier(901, "SOCIETE EXEMPLE")
    assert decider(client, h, job, action="aucune").json()["charte"]["statut"] == "AUCUNE"
    assert client.get(f"/api/admin/diagnostics/{job}/charte/fichier", headers=h).status_code == 404
    r = decider(client, h, job, action="reinitialiser")
    assert r.status_code == 200 and r.json()["charte"]["statut"] == "SUGGEREE"  # le nom est proche : redevient une suggestion


def test_decision_sans_changement_ne_trace_rien(client, tok, h):
    ids = charger(client, h, 901)
    job = ancien_client(client, tok, avec_chiffres=False, raison_sociale="Société Exemple")
    decider(client, h, job, action="confirmer", catalogue_id=ids[901])
    n = len(client.sb.tables["audit_logs"])
    assert decider(client, h, job, action="confirmer", catalogue_id=ids[901]).status_code == 200
    assert len(client.sb.tables["audit_logs"]) == n


def test_decision_refus_et_droits(client, tok, h, lecture):
    ids = charger(client, h, 901)
    job = ancien_client(client, tok, avec_chiffres=False)
    for corps, code in (({"action": "confirmer"}, 404), ({"action": "confirmer", "catalogue_id": "pas-un-uuid"}, 404),
                        ({"action": "confirmer", "catalogue_id": "00000000-0000-0000-0000-000000000000"}, 404), ({"action": "jeter"}, 422), ({}, 422)):
        assert decider(client, h, job, **corps).status_code == code, corps
    assert decider(client, lecture, job, action="aucune").status_code == 403
    assert client.get(f"/api/admin/diagnostics/{job}/charte/fichier", headers=lecture).status_code == 404  # rien de confirmé
    prospect = post(client, tok, type_client="PROSPECT").json()["job_id"]
    assert decider(client, h, prospect, action="aucune").status_code == 409
    assert decider(client, h, "pas-un-uuid", action="aucune").status_code == 404
    assert charte_de(client, job)["statut"] == "SUGGEREE" and charte_de(client, job)["catalogue_id"] == ids[901]  # aucun refus n'a rien changé


def test_la_decision_ramene_un_rapport_pret_a_regenerer(client, tok, h):
    ids = charger(client, h, 901)
    job = pret_a_valider(client, tok, h, raison_sociale="Société Exemple")
    r = decider(client, h, job, action="confirmer", catalogue_id=ids[901])
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["statut"] == "A_COMPLETER" and corps["a_valider"] is False and "Rapport à régénérer" in corps["elements_manquants"][0]
    assert envoyer(client, h, job).status_code == 409  # plus « à valider » : il faut régénérer
    assert client.post(f"/api/admin/diagnostics/{job}/generer", headers=h).status_code == 200
    assert vue(client, h, job)["statut"] == "A_VALIDER"


def test_decision_impossible_apres_l_envoi(client, tok, h):
    ids = charger(client, h, 901)
    job = pret_a_valider(client, tok, h)
    assert decider(client, h, job, action="aucune").status_code == 200  # rapport régénéré
    assert client.post(f"/api/admin/diagnostics/{job}/generer", headers=h).status_code == 200
    assert envoyer(client, h, job).status_code == 200
    for corps in ({"action": "aucune"}, {"action": "confirmer", "catalogue_id": ids[901]}, {"action": "reinitialiser"}):
        assert decider(client, h, job, **corps).status_code == 409


# ------------------------------------------------------------------ « Valider l'envoi » exige une décision sur le courrier
def test_valider_l_envoi_exige_de_traiter_le_courrier(client, tok, h):
    ids = charger(client, h, 901)
    job = pret_a_valider(client, tok, h, raison_sociale="Société Exemple")  # courrier suggéré, pas confirmé
    for _ in range(2):
        r = envoyer(client, h, job)
        assert r.status_code == 409 and r.json()["code"] == "charte_a_traiter" and "Courrier d'honoraires" in r.json()["detail"]
        assert ligne(client, job)["etape"] == "TERMINE"  # rien n'a été pris ni envoyé
        decider(client, h, job, action="reinitialiser")
        client.post(f"/api/admin/diagnostics/{job}/generer", headers=h)
    assert not [i for i in client.sb.invocations if i[1].get("type") in (None, "rapport")]
    assert decider(client, h, job, action="confirmer", catalogue_id=ids[901]).status_code == 200
    assert client.post(f"/api/admin/diagnostics/{job}/generer", headers=h).status_code == 200
    assert envoyer(client, h, job).status_code == 200 and vue(client, h, job)["statut"] == "ENVOYE"


def test_valider_l_envoi_sans_aucun_courrier_trouve_est_refuse_puis_accepte_avec_aucune(client, tok, h):
    job = pret_a_valider(client, tok, h, raison_sociale="Entreprise sans courrier")
    assert vue(client, h, job)["charte"]["statut"] == "NON_TROUVEE"
    assert envoyer(client, h, job).json()["code"] == "charte_a_traiter"
    assert decider(client, h, job, action="aucune").status_code == 200
    assert client.post(f"/api/admin/diagnostics/{job}/generer", headers=h).status_code == 200
    assert envoyer(client, h, job).status_code == 200


def test_le_prospect_n_est_pas_concerne_par_le_courrier(client, tok, h):
    job = post(client, tok, type_client="PROSPECT", saisie_manuelle=SAISIE).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"  # envoi automatique inchangé


# ------------------------------------------------------------------ le rapport (page 5) et le renvoi
def test_le_rapport_reprend_le_courrier_confirme(client, tok, h):
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    job = pret_a_valider(client, tok, h)
    md = client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode()
    assert "Votre courrier d'honoraires 2027" in md and "DCK/HON-2027/n°901" in md and "J'accepte la proposition d'honoraires ci-dessus" in md
    assert "133 000 F CFA" in md and "Client actuel : votre courrier remplace la proposition" not in md
    sans = pret_a_valider(client, client.sb.add_user("sans@exemple.ci"), h, raison_sociale="Entreprise sans courrier")  # autre e-mail, autre nom
    md_sans = client.sb.storage["rapports"][f"{ligne(client, sans)['user_id']}/{sans}.md"].decode()
    # sans courrier confirmé : l'honoraire calculé sur le chiffre d'affaires remplace le courrier (jamais l'ancienne proposition type)
    assert "Votre courrier d'honoraires 2027" not in md_sans and "Client actuel : votre courrier remplace la proposition" not in md_sans
    assert "Votre honoraire 2027" in md_sans and "Honoraire annuel 2027" in md_sans


def test_le_rapport_ignore_un_courrier_seulement_suggere(client, tok, h):
    charger(client, h, 901)
    job = pret_a_valider(client, tok, h, raison_sociale="Société Exemple")
    md = client.sb.storage["rapports"][f"{ligne(client, job)['user_id']}/{job}.md"].decode()
    assert "Votre courrier d'honoraires 2027" not in md and "133" not in md


def test_un_dossier_depose_avant_la_regle_est_mis_en_validation_au_traitement(client, tok, h):
    job = ancien_client(client, tok)
    ligne(client, job)["donnees"].pop("validation_requise")  # dépôt antérieur à la règle : envoi automatique à l'époque
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    assert traiter(client, tok, job)["statut"] == "PDF"  # jamais « envoyé » : en attente de validation
    assert ligne(client, job)["donnees"]["validation_requise"] is True and not [i for i in client.sb.invocations if i[1].get("type") in (None, "rapport")]


def test_renvoyer_un_rapport_a_valider_est_refuse(client, tok, h):
    job = pret_a_valider(client, tok, h)
    r = client.post(f"/api/admin/diagnostics/{job}/renvoyer", headers=h)
    assert r.status_code == 409 and "validation" in r.json()["detail"]
    assert ligne(client, job)["etape"] == "TERMINE" and not [i for i in client.sb.invocations if i[1].get("type") in (None, "rapport")]
    assert decider(client, h, job, action="aucune").status_code == 200
    assert client.post(f"/api/admin/diagnostics/{job}/generer", headers=h).status_code == 200
    assert envoyer(client, h, job).status_code == 200
    assert client.post(f"/api/admin/diagnostics/{job}/renvoyer", headers=h).status_code == 200  # envoyé : le renvoi reste possible


# ------------------------------------------------------------------ côté visiteur
def envoye_avec_courrier(client, tok, h, **over) -> str:
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    job = pret_a_valider(client, tok, h, **over)
    assert envoyer(client, h, job).status_code == 200
    return job


def test_le_visiteur_ne_voit_le_courrier_qu_apres_l_envoi(client, tok, h):
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    job = pret_a_valider(client, tok, h)
    assert vue(client, h, job)["charte"]["statut"] == "CONFIRMEE"
    assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["charte"] is None  # confirmé mais pas envoyé
    assert client.get("/api/me/diagnostics", headers=auth(tok)).json()[0]["charte"] is None
    assert client.get(f"/api/diagnostics/{job}/charte", headers=auth(tok)).status_code == 404
    assert client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "accepte"}, headers=auth(tok)).status_code == 409
    assert envoyer(client, h, job).status_code == 200
    resume = client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["charte"]
    assert resume == client.get("/api/me/diagnostics", headers=auth(tok)).json()[0]["charte"]
    assert resume["disponible"] is True and resume["reference"] == "DCK/HON-2027/n°901" and resume["honoraire_2027"] == 133_000
    assert resume["honoraire_actuel"] == 111_000 and resume["date_effet"] == "2027-04-01" and resume["date_reponse"] == "2027-01-15"
    assert [c["code"] for c in resume["coupon"]] == ["accepte", "entretien"] and resume["reponse"] is None and resume["formules"] is None
    r = client.get(f"/api/diagnostics/{job}/charte", headers=auth(tok))
    assert r.status_code == 200 and r.content == courrier(901, "SOCIETE EXEMPLE") and r.headers["content-type"] == DOCX
    assert "telechargement_charte" in [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job]


def test_resume_visiteur_ancien_client_et_en_relecture(client, tok, h):
    ids = charger(client, h, 901)
    courrier_de(client, h, ids[901], email="direction@exemple.ci")
    prospect = post(client, tok, type_client="PROSPECT", saisie_manuelle=SAISIE).json()["job_id"]
    traiter(client, tok, prospect)
    job = pret_a_valider(client, tok, h)
    resumes = {r["job_id"]: r for r in client.get("/api/me/diagnostics", headers=auth(tok)).json()}
    assert (resumes[job]["ancien_client"], resumes[job]["en_relecture"], resumes[job]["charte"]) == (True, True, None)
    assert (resumes[prospect]["ancien_client"], resumes[prospect]["en_relecture"], resumes[prospect]["charte"]) == (False, False, None)
    assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["en_relecture"] is True
    assert envoyer(client, h, job).status_code == 200
    apres = client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()
    assert apres["ancien_client"] is True and apres["en_relecture"] is False and apres["charte"]["disponible"] is True
    attente = ancien_client(client, tok, avec_chiffres=False)  # à compléter : pas encore de rapport, donc pas « en relecture »
    assert client.get(f"/api/diagnostics/{attente}", headers=auth(tok)).json()["en_relecture"] is False


def test_un_visiteur_ne_telecharge_pas_le_courrier_d_un_autre(client, tok, h):
    job = envoye_avec_courrier(client, tok, h)
    autre = client.sb.add_user("autre@exemple.ci")
    assert client.get(f"/api/diagnostics/{job}/charte", headers=auth(autre)).status_code == 404
    assert client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "accepte"}, headers=auth(autre)).status_code == 404
    assert client.get(f"/api/diagnostics/{job}", headers=auth(autre)).status_code == 404
    assert client.get(f"/api/diagnostics/{job}/charte").status_code == 401
    assert charte_de(client, job)["reponse"] is None


def test_courrier_suggere_ou_ecarte_jamais_visible_du_visiteur(client, tok, h):
    charger(client, h, 901)
    for decision in ("suggere", "aucune"):
        job = pret_a_valider(client, tok, h, raison_sociale="Société Exemple")
        if decision == "aucune":
            decider(client, h, job, action="aucune")
            client.post(f"/api/admin/diagnostics/{job}/generer", headers=h)
        else:
            ligne(client, job)["etape"] = "ENVOYE"  # même un dossier sorti sans décision (cas anormal) ne montre pas un courrier suggéré
        if decision == "aucune":
            assert envoyer(client, h, job).status_code == 200
        assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["charte"] is None
        assert client.get(f"/api/diagnostics/{job}/charte", headers=auth(tok)).status_code == 404
        assert client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "accepte"}, headers=auth(tok)).status_code == 409


def test_reponse_du_visiteur_au_coupon(client, tok, h):
    job = envoye_avec_courrier(client, tok, h)
    for corps in ({"code": "formule_a"}, {"code": ""}, {}, {"code": "ACCEPTE"}):  # hors coupon : refusé
        assert client.post(f"/api/diagnostics/{job}/charte/reponse", json=corps, headers=auth(tok)).status_code == 422, corps
    assert charte_de(client, job)["reponse"] is None
    r = client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "accepte"}, headers=auth(tok))
    assert r.status_code == 200 and r.json()["ok"] is True
    rep = r.json()["reponse"]
    assert rep["code"] == "accepte" and rep["libelle"] == "J'accepte la proposition d'honoraires ci-dessus" and rep["le"]
    assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["charte"]["reponse"] == rep
    assert vue(client, h, job)["charte"]["reponse"] == rep
    # la dernière réponse compte
    assert client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "entretien"}, headers=auth(tok)).json()["reponse"]["code"] == "entretien"
    assert charte_de(client, job)["reponse"] == "entretien" and len([r for r in client.sb.tables["chartes_honoraires"] if r["rapport_id"] == job]) == 1
    assert [a["action"] for a in client.sb.tables["audit_logs"] if a["rapport_id"] == job].count("reponse_charte : accepte") == 1


def test_export_csv_colonnes_charte_et_reponse(client, tok, h):
    job = envoye_avec_courrier(client, tok, h)
    client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "entretien"}, headers=auth(tok))
    prospect = post(client, tok, type_client="PROSPECT").json()["job_id"]
    sans = ancien_client(client, client.sb.add_user("sans@exemple.ci"), raison_sociale="Entreprise sans courrier")
    suggere = ancien_client(client, client.sb.add_user("proche@exemple.ci"), raison_sociale="Société Exemple")
    r = client.get("/api/admin/diagnostics.csv", headers=h)
    assert r.status_code == 200
    lignes = list(csv.reader(io.StringIO(r.text.lstrip("﻿")), delimiter=";"))
    entete, corps = lignes[0], {row[0]: row for row in lignes[1:]}
    assert entete[-2:] == ["Charte", "Réponse"]
    assert corps[ligne(client, job)["reference"]][-2:] == ["établie", "Je souhaite un entretien avant de répondre"]
    assert corps[ligne(client, prospect)["reference"]][-2:] == ["", ""] and corps[ligne(client, sans)["reference"]][-2:] == ["", ""]
    assert corps[ligne(client, suggere)["reference"]][-2:] == ["suggérée", ""]


def test_charte_dans_la_liste_et_le_detail_admin(client, tok, h):
    ids = charger(client, h, 901)
    job = ancien_client(client, tok, avec_chiffres=False, raison_sociale="Société Exemple")
    prospect = post(client, tok, type_client="PROSPECT").json()["job_id"]
    en_liste = {d["job_id"]: d for d in client.get("/api/admin/diagnostics", headers=h).json()}
    assert en_liste[prospect]["charte"] is None and en_liste[job]["charte"]["statut"] == "SUGGEREE"
    assert en_liste[job]["charte"]["catalogue_id"] == ids[901]
    assert vue(client, h, job)["charte"] == en_liste[job]["charte"] and vue(client, h, prospect)["charte"] is None


# ------------------------------------------------------------------ rétention : purge à 30 jours et effacement
def test_purge_garde_la_reponse_et_supprime_les_fichiers_planning(client, tok, h):
    job = envoye_avec_courrier(client, tok, h)
    client.post(f"/api/diagnostics/{job}/charte/reponse", json={"code": "accepte"}, headers=auth(tok))
    row = ligne(client, job)
    base = row["chemin_fichier"][: -len(".docx")]
    for suffixe in ("-planning.docx", "-planning.ics"):
        client.sb.storage["rapports"][base + suffixe] = b"planning"
    assert {base + ".docx", base + ".md", base + "-planning.docx", base + "-planning.ics"} <= set(client.sb.storage["rapports"])
    row["created_at"] = (datetime.now(UTC) - timedelta(days=40)).isoformat()
    assert client.get("/api/cron/purge", headers=auth("secret-cron-test")).json()["rapports"] == 1
    assert [k for k in client.sb.storage["rapports"] if not k.startswith("chartes/")] == []  # rapport ET planning supprimés
    assert any(k.startswith("chartes/") for k in client.sb.storage["rapports"])  # le courrier du catalogue reste
    conservee = client.sb.tables["chartes_honoraires"]
    assert len(conservee) == 1 and conservee[0]["rapport_id"] is None and conservee[0]["reponse"] == "accepte"
    assert conservee[0]["reference"] == "DCK/HON-2027/n°901" and conservee[0]["raison_sociale"] == "SOCIETE EXEMPLE"
    liste = client.get("/api/admin/chartes", headers=h).json()["chartes"][0]
    assert liste["reponses"] == [{"dossier": None, "code": "accepte", "libelle": "J'accepte la proposition d'honoraires ci-dessus", "le": conservee[0]["reponse_le"]}]


def test_effacement_des_donnees_supprime_le_rattachement(client, tok, h):
    job = envoye_avec_courrier(client, tok, h)
    autre = client.sb.add_user("autre@exemple.ci")
    autre_job = post(client, autre, type_client="ACTUEL", raison_sociale="Boutique Demo", saisie_manuelle=SAISIE).json()["job_id"]
    assert charte_de(client, job) is not None
    assert client.delete("/api/me", headers=auth(tok)).json() == {"ok": True}
    assert charte_de(client, job) is None and client.sb.tables["chartes_honoraires"] == []
    assert vue(client, h, autre_job)["charte"]["statut"] == "NON_TROUVEE"
    assert [c["numero"] for c in client.get("/api/admin/chartes", headers=h).json()["chartes"]] == [901]  # le catalogue n'est pas touché


# ------------------------------------------------------------------ pas de fuite
def test_aucun_montant_dans_les_journaux_applicatifs(client, tok, h, caplog):
    caplog.set_level("DEBUG")
    envoye_avec_courrier(client, tok, h)
    importer(client, h, ("c902.docx", courrier(902, "BOUTIQUE DEMO", genre="PROPOSITION")), ("lettre.docx", fabriquer_docx("rien")))
    texte = "\n".join(r.getMessage() for r in caplog.records)
    assert "133" not in texte and "111" not in texte and "SOCIETE EXEMPLE" not in texte
    assert not any(MONTANT_VISIBLE.search(a["action"]) for a in client.sb.tables["audit_logs"])
