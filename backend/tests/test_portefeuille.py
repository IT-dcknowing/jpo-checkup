"""Portefeuille JPO : import du fichier de suivi, case « Venu », fiche complétée, check-up KPI d'une page et offre 2027."""
import csv
import io

import pytest
from app import portefeuille as pf
from test_api import admin_headers, auth, client  # noqa: F401 (fixtures)

CSV_SUIVI = (
    "﻿numero;raison_sociale;telephone;collaborateur;notes_appel;venu;jour_prevu;rhflow;sellflow;comptaflow;legalflow;taskflow\n"
    "1;Atelier Démo;0102030405;Awa;DEJA VENU LE MERCREDI;oui;2026-12-16;;demo@exemple.ci;compta@exemple.ci;;\n"
    "2;Société Exemple SARL;;;ok confirmé;;2026-12-17;rh@exemple.ci;;;;\n"
    "3;;;;;;;;;;;\n"
    "4;Mauvaise Date;;;;;17/12;;;;;\n"
    "5;atelier demo;;;doublon;;;;;;;\n"
)


@pytest.fixture
def h(client):
    return {**admin_headers(client), "X-Checkup": "1"}


def importer(client, h, texte=CSV_SUIVI):
    r = client.post("/api/admin/portefeuille/import", json={"csv": texte}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def par_nom(client, h, nom):
    clients = client.get("/api/admin/portefeuille", headers=h).json()["clients"]
    return next(c for c in clients if c["raison_sociale"] == nom)


# ------------------------------------------------------------------ fonctions pures
def test_cle_sans_accents_ni_ponctuation():
    assert pf.cle("L'Atelier démo") == "LATELIERDEMO"
    assert pf.cle("Étude  Maître-Dé") == pf.cle("ETUDE MAITRE DE")


def test_kpi_rentable_marge_propre_et_conseils():
    c = {"chiffres": {"ca": 20_000_000, "sous_traitance": 16_000_000, "charges_externes": 1_000_000, "charges_personnel": 1_000_000,
                      "tva_collectee": 3_600_000, "tva_deductible": 2_900_000, "ca_fne": 15_000_000, "creances_clients": 5_000_000,
                      "tva_a_jour": "non"}}
    k = pf.fiche_kpi(c)
    assert k["resultat"] == 2_000_000 and k["resultat_estime"] and k["verdict"] == "rentable" and k["reste_pour_100"] == 10
    assert k["marge_propre"] == 4_000_000 and k["marge_propre_pct"] == 20.0
    assert k["depenses"][0] == {"poste": "Prestataires externes", "montant": 16_000_000, "pct_ca": 80.0}
    assert k["tva_a_payer"] == 700_000 and k["ecart_fne"] == 5_000_000 and k["delai_clients_j"] == 90
    assert len(k["conseils"]) == 3 and "prestataires" in k["conseils"][0] and "FNE" in k["conseils"][1]


def test_kpi_deficitaire_equilibre_et_vide():
    assert pf.fiche_kpi({"chiffres": {"ca": 100, "achats": 150}})["verdict"] == "deficitaire"
    assert pf.fiche_kpi({"chiffres": {"ca": 1000, "resultat_net": 5}})["verdict"] == "equilibre"
    vide = pf.fiche_kpi({})
    assert not vide["complet"] and vide["verdict"] is None and vide["conseils"]
    k = pf.fiche_kpi({"chiffres": {"ca": 1000, "resultat_net": 100, "tresorerie": -5, "charges_personnel": 500}})
    assert any("trésorerie" in x for x in k["conseils"]) and any("salaires" in x.lower() for x in k["conseils"])


def test_recommandations_selon_le_client():
    base = {r["code"]: r["statut"] for r in pf.recommandations({})}
    assert base == {"comptaflow": "recommande", "sellflow": "optionnel", "rhflow": "optionnel", "legalflow": "optionnel", "taskflow": "optionnel"}
    plein = {r["code"]: r["statut"] for r in pf.recommandations({"effectif": 3, "secteur": "Commerce", "prestations": ["Juridique"]})}
    assert plein["sellflow"] == plein["rhflow"] == plein["legalflow"] == "recommande"


def test_offre_chiffree_a_completer_puis_total():
    c = {"honoraires_mensuels": 50_000, "comptes_apps": {"sellflow": "x@y.ci"}}
    tarifs = {"comptaflow": {"prix_mensuel": 20_000}, "sellflow": {"prix_mensuel": None}}
    o = pf.offre_chiffree(c, tarifs)
    assert o["choisies"] == ["comptaflow", "sellflow"] and o["total_2027"] is None
    assert o["a_completer"] == ["honoraires de base 2027", "SellFlow"]
    c.update(honoraires_2027=30_000, offre={"apps": ["comptaflow"]})
    o = pf.offre_chiffree(c, tarifs)
    # base 30 000 + socle des applications 10 000 + ComptaFlow 20 000
    assert o["total_2027"] == 60_000 and o["socle_mensuel"] == 10_000 and o["ecart"] == 10_000 and o["a_completer"] == []


def test_validation_refuse_les_champs_inconnus_et_mauvais_types():
    with pytest.raises(pf.Invalide) as e:
        pf.valider({"inconnu": 1, "effectif": -2, "email_contact": "pas-un-mail", "jour_prevu": "demain", "raison_sociale": " ",
                    "prestations": "x", "chiffres": {"ca": "abc", "zz": 1, "tva_a_jour": "peut-être"},
                    "entretien": {"note_collaboration": 9, "x": 1}, "offre": {"apps": ["autre"]}})
    texte = " | ".join(e.value.erreurs)
    for attendu in ("inconnu", "effectif", "email_contact", "jour_prevu", "raison_sociale : obligatoire", "prestations", "chiffres.ca",
                    "chiffres.zz", "tva_a_jour", "note_collaboration", "entretien.x", "offre.apps"):
        assert attendu in texte
    with pytest.raises(pf.Invalide):
        pf.valider([1])
    with pytest.raises(pf.Invalide):
        pf.valider({"chiffres": [], "entretien": [], "offre": []})
    assert pf.valider({"chiffres": {"ca": "1 200 000", "resultat_net": -5}, "telephone": ""}) == \
        {"chiffres": {"ca": 1_200_000, "resultat_net": -5}, "telephone": None}
    with pytest.raises(pf.Invalide):
        pf.valider({"notes_appel": 5})
    with pytest.raises(pf.Invalide):
        pf.valider({"ncc": "x" * 41})
    with pytest.raises(pf.Invalide):
        pf.valider_tarifs({"inconnue": 1})
    with pytest.raises(pf.Invalide):
        pf.valider_tarifs([])


def test_lecture_import_sans_colonne_entreprise():
    with pytest.raises(pf.Invalide):
        pf.lire_import("a,b\n1,2\n")
    lignes, erreurs = pf.lire_import("Entreprise,Collaborateurs,Email\n,,\n???,,\nACME,Awa,contact@acme.ci\n")
    assert lignes == [{"raison_sociale": "ACME", "cle": "ACME", "collaborateur": "Awa", "email_contact": "contact@acme.ci"}]
    assert erreurs == ["ligne 3 : nom d'entreprise illisible"]


# ------------------------------------------------------------------ API
def test_import_puis_reimport_sans_rien_effacer(client, h):
    r = importer(client, h)
    assert r["crees"] == 2 and r["mis_a_jour"] == 0 and r["nb_erreurs"] == 3
    assert any("entreprise manquante" in e for e in r["erreurs"]) and any("jour_prevu" in e for e in r["erreurs"])
    assert any("en double" in e for e in r["erreurs"])
    atelier = par_nom(client, h, "Atelier Démo")
    assert atelier["venu"] and atelier["venu_le"] and atelier["comptes_apps"] == {"sellflow": "demo@exemple.ci", "comptaflow": "compta@exemple.ci"}
    assert client.patch(f"/api/admin/portefeuille/{atelier['id']}", json={"telephone": "0700000000"}, headers=h).status_code == 200
    r = importer(client, h, "Entreprise;Telephone;deja appele;sellflow\nATELIER DEMO;0102030405;rappelé;autre@exemple.ci\nNouvelle;;;\n")
    assert r == {"crees": 1, "mis_a_jour": 1, "erreurs": [], "nb_erreurs": 0}
    atelier = par_nom(client, h, "Atelier Démo")
    assert atelier["telephone"] == "0700000000" and atelier["notes_appel"] == "rappelé"
    assert atelier["comptes_apps"]["sellflow"] == "demo@exemple.ci"  # le compte déjà connu est gardé
    assert importer(client, h, "Entreprise;Telephone\nATELIER DEMO;0102030405\n")["mis_a_jour"] == 0


def test_import_refuse_un_corps_vide_ou_sans_entete(client, h):
    assert client.post("/api/admin/portefeuille/import", json={"csv": ""}, headers=h).status_code == 422
    assert client.post("/api/admin/portefeuille/import", json={"csv": "a;b\n1;2"}, headers=h).status_code == 422


def test_liste_venu_et_fiche_complete(client, h):
    importer(client, h)
    liste = client.get("/api/admin/portefeuille", headers=h).json()
    assert [c["raison_sociale"] for c in liste["clients"]] == ["Atelier Démo", "Société Exemple SARL"]
    assert len(liste["tarifs"]) == 5 and liste["role"] == "conseiller" and "a_chiffres" in liste["clients"][0]
    pid = par_nom(client, h, "Société Exemple SARL")["id"]
    r = client.post(f"/api/admin/portefeuille/{pid}/venu", json={"venu": True}, headers=h)
    assert r.json()["venu"] is True and r.json()["venu_le"]
    assert client.post(f"/api/admin/portefeuille/{pid}/venu", json={"venu": "oui"}, headers=h).status_code == 422
    assert client.post(f"/api/admin/portefeuille/{pid}/venu", json={"venu": False}, headers=h).json()["venu_le"] is None
    corps = {"ncc": "1234567A", "effectif": 4, "prestations": ["Tenue comptable", "Paie et déclarations sociales (CNPS)"],
             "honoraires_mensuels": 75_000, "honoraires_2027": 60_000, "jour_prevu": "2026-12-17",
             "chiffres": {"exercice": "2025", "ca": 20_000_000, "sous_traitance": 16_000_000, "resultat_net": 2_000_000},
             "entretien": {"note_collaboration": 4, "perspectives_2027": "Ouvrir une agence"}, "offre": {"apps": ["comptaflow", "rhflow"]}}
    r = client.patch(f"/api/admin/portefeuille/{pid}", json=corps, headers=h)
    assert r.status_code == 200, r.text
    fiche = client.get(f"/api/admin/portefeuille/{pid}", headers=h).json()
    assert fiche["kpi"]["verdict"] == "rentable" and fiche["kpi"]["marge_propre"] == 4_000_000
    assert fiche["offre_2027"]["choisies"] == ["comptaflow", "rhflow"] and fiche["offre_2027"]["total_2027"] is None
    assert client.put("/api/admin/tarifs", json={"comptaflow": 25_000, "rhflow": "15 000"}, headers=h).status_code == 200
    fiche = client.get(f"/api/admin/portefeuille/{pid}", headers=h).json()
    assert fiche["offre_2027"]["total_2027"] == 110_000 and fiche["offre_2027"]["ecart"] == 35_000  # socle de 10 000 F compris
    assert client.get("/api/admin/tarifs", headers=h).json()["tarifs"][0]["prix_mensuel"] == 25_000
    assert client.put("/api/admin/tarifs", json={"x": 1}, headers=h).status_code == 422
    r = client.patch(f"/api/admin/portefeuille/{pid}", json={"chiffres": {"ca": "beaucoup"}}, headers=h)
    assert r.status_code == 422 and "chiffres.ca" in r.json()["detail"][0]
    assert client.patch(f"/api/admin/portefeuille/{pid}", json={"raison_sociale": "Atelier demo"}, headers=h).status_code == 409
    assert client.patch(f"/api/admin/portefeuille/{pid}", json={"raison_sociale": "Exemple Renommée"}, headers=h).json()["cle"] == "EXEMPLERENOMMEE"
    actions = [a["action"] for a in client.sb.tables["audit_logs"]]
    assert any(a.startswith("portefeuille_venu") for a in actions) and any(a.startswith("portefeuille_maj") for a in actions)


def test_ajout_client_non_inscrit_et_introuvable(client, h):
    r = client.post("/api/admin/portefeuille", json={"raison_sociale": "Client Surprise", "telephone": "0101"}, headers=h)
    assert r.status_code == 200 and r.json()["venu"] is False and r.json()["kpi"]["complet"] is False
    assert client.post("/api/admin/portefeuille", json={"raison_sociale": "client surprise"}, headers=h).status_code == 409
    assert client.post("/api/admin/portefeuille", json={"telephone": "1"}, headers=h).status_code == 422
    assert client.post("/api/admin/portefeuille", json={"effectif": "x", "raison_sociale": "A"}, headers=h).status_code == 422
    assert client.get("/api/admin/portefeuille/pas-un-uuid", headers=h).status_code == 404
    assert client.get("/api/admin/portefeuille/00000000-0000-0000-0000-000000000000", headers=h).status_code == 404


def test_export_plan_2027(client, h):
    importer(client, h)
    r = client.get("/api/admin/portefeuille.csv", headers=h)
    assert r.status_code == 200 and r.text.startswith("﻿")
    lignes = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿")), delimiter=";"))
    assert lignes[0]["entreprise"] == "Atelier Démo" and lignes[0]["venu"] == "oui"
    assert lignes[0]["applications_2027"] == "ComptaFlow + SellFlow" and lignes[0]["total_2027"] == "à compléter"


def test_droits_lecture_seule_et_sans_connexion(client, h, settings):
    importer(client, h)
    pid = par_nom(client, h, "Atelier Démo")["id"]
    settings.admin_accounts["lecture@dc-knowing.ci"] = {"secret": "mdp-lecture-seule", "totp": "", "role": "lecture"}
    lecture = {**auth(client.post("/api/admin/login", json={"email": "lecture@dc-knowing.ci", "password": "mdp-lecture-seule"})
                      .cookies["ck_admin"]), "X-Checkup": "1"}
    assert client.get("/api/admin/portefeuille", headers=lecture).status_code == 200
    assert client.get(f"/api/admin/portefeuille/{pid}", headers=lecture).status_code == 200
    for r in (client.post(f"/api/admin/portefeuille/{pid}/venu", json={"venu": True}, headers=lecture),
              client.patch(f"/api/admin/portefeuille/{pid}", json={"ncc": "1"}, headers=lecture),
              client.post("/api/admin/portefeuille/import", json={"csv": CSV_SUIVI}, headers=lecture),
              client.put("/api/admin/tarifs", json={"comptaflow": 1}, headers=lecture),
              client.get("/api/admin/portefeuille.csv", headers=lecture)):
        assert r.status_code == 403
    client.cookies.clear()
    assert client.get("/api/admin/portefeuille").status_code == 401


# ------------------------------------------------------------------ fiche honoraires remplie en ligne
FICHE = {"missions": {"tenue": {"coche": True}, "tva": {"coche": True}, "bilan": {"coche": True}, "autre": {"coche": True, "libelle": "Recouvrement"}},
         "groupes": {"compta": {"montant": "50 000"}, "etats": {"periode": "A", "montant": 600_000}},
         "ca": "30 000 000", "ca_exercice": "2025",
         "apps": {"sellflow": {"coche": True, "montant": 25_000}, "rhflow": {"coche": False, "montant": 15_000}},
         "autre_app": {"coche": True, "libelle": "Site web", "montant": 5_000},
         "cga": [{"libelle": "Adhésion", "montant": "50 000"}, {"libelle": "Cotisation", "montant": 36_000}, {"libelle": "", "montant": None}],
         "interlocuteur": "M. Kouassi, gérant", "portail": "https://portail.exemple.ci", "remarques": "Pièces en retard", "rempli_par": "Awa"}


def test_calcul_honoraires_1_pour_cent_du_ca_plus_applications():
    h = pf.valider({"honoraires": FICHE})["honoraires"]
    assert h["groupes"]["compta"] == {"montant": 50_000, "periode": "M"} and h["missions"]["tenue"] == {"coche": True}
    assert h["cga"] == [{"libelle": "Adhésion", "montant": 50_000}, {"libelle": "Cotisation", "montant": 36_000}]
    calc = pf.calcul_honoraires(h)
    assert calc["actuel_annuel"] == 12 * 50_000 + 600_000 and calc["actuel_mensuel"] == 100_000 and calc["source_actuel"] == "rubriques"
    assert calc["base_2027_annuel"] == 300_000 and calc["base_2027_mensuel"] == 25_000 and calc["apps_mensuel"] == 30_000
    # 1 % du CA ÷ 12 (25 000) + socle des applications (10 000) + applications (30 000)
    assert calc["socle_mensuel"] == 10_000
    assert calc["h2027_mensuel"] == 65_000 and calc["h2027_annuel"] == 300_000 + 12 * (10_000 + 30_000) and calc["ecart_mensuel"] == -35_000
    assert calc["cga_total"] == 86_000 and calc["missions_cochees"] == 4
    # Honoraire actuel saisi directement : il prime sur les rubriques.
    assert pf.calcul_honoraires({**h, "actuel": {"montant": 80_000, "periode": "M"}})["actuel_mensuel"] == 80_000
    # Minimum de 60 000 F par an ; sur devis au-delà de 200 M F de CA ; CA repris des chiffres du client.
    petit = pf.calcul_honoraires({"ca": 1_000_000})
    assert petit["base_2027_annuel"] == 60_000 and petit["minimum_applique"] and petit["base_2027_mensuel"] == 5_000
    gros = pf.calcul_honoraires({"ca": 300_000_000})
    assert gros["statut_2027"] == "SUR_DEVIS" and gros["h2027_mensuel"] is None
    repris = pf.calcul_honoraires({}, ca_secours=12_000_000, actuel_mensuel_secours=40_000)
    assert repris["source_ca"] == "chiffres" and repris["base_2027_mensuel"] == 10_000 and repris["actuel_mensuel"] == 40_000
    vide = pf.calcul_honoraires(None)
    assert vide["actuel_mensuel"] is None and vide["h2027_mensuel"] is None and vide["cga_total"] is None and vide["missions_cochees"] == 0
    assert [g["code"] for g in pf.missions_publiques()] == ["compta", "etats", "juridique", "fiscal", "social", "conseil"]


def test_fiche_honoraires_derive_prestations_honoraires_et_offre():
    out = pf.valider({"honoraires": FICHE})
    assert out["honoraires_mensuels"] == 100_000 and out["honoraires_2027"] == 25_000
    assert len(out["prestations"]) == 4 and out["offre"] == {"apps": ["sellflow"]}
    offre = pf.offre_chiffree({**out, "comptes_apps": {}}, {"sellflow": {"prix_mensuel": 40_000}})
    assert offre["total_2027"] == 60_000 and offre["lignes"][0]["prix_mensuel"] == 25_000
    # Sans CA dans la fiche, celui des chiffres envoyés avec elle sert.
    assert pf.valider({"honoraires": {}, "chiffres": {"ca": 24_000_000}})["honoraires_2027"] == 20_000
    # Une fiche vide ne touche pas aux honoraires déjà connus.
    assert pf.valider({"honoraires": {}}) == {"honoraires": {"missions": {}, "apps": {}}}


@pytest.mark.parametrize("fiche, attendu", [
    ([], "honoraires : objet attendu"),
    ({"zz": 1}, "honoraires.zz"),
    ({"missions": []}, "honoraires.missions"),
    ({"missions": {"inconnue": {"coche": True}}}, "mission inconnue"),
    ({"missions": {"tva": {"coche": "oui"}}}, "coche"),
    ({"missions": {"tva": {"periode": "T", "montant": 1}}}, "periode"),
    ({"missions": {"tva": {"montant": -1}}}, "montant"),
    ({"missions": {"tva": {"montant": 10 ** 12}}}, "montant"),
    ({"missions": {"tva": {"x": 1}}}, "honoraires.missions.tva"),
    ({"apps": {"autre": {"coche": True}}}, "application inconnue"),
    ({"apps": []}, "honoraires.apps"),
    ({"remarques": "x" * 1001}, "remarques"),
    ({"groupes": {"zz": {"montant": 1}}}, "rubrique inconnue"),
    ({"groupes": {"compta": {"periode": "S", "montant": 1}}}, "periode"),
    ({"actuel": {"montant": "beaucoup"}}, "honoraires.actuel.montant"),
    ({"ca": -5}, "honoraires.ca"),
    ({"cga": {}}, "honoraires.cga"),
    ({"cga": [{"libelle": "x"}] * 9}, "honoraires.cga"),
    ({"cga": [{"taux": 1}]}, "honoraires.cga.0"),
    ({"cga": [{"montant": "x"}]}, "honoraires.cga.0.montant"),
])
def test_fiche_honoraires_refuse_les_valeurs_invalides(fiche, attendu):
    with pytest.raises(pf.Invalide) as e:
        pf.valider({"honoraires": fiche})
    assert attendu in " | ".join(e.value.erreurs)


def test_fiche_honoraires_enregistree_par_client(client, h):
    importer(client, h)
    liste = client.get("/api/admin/portefeuille", headers=h).json()
    assert liste["missions"][0]["missions"][0] == {"code": "tenue", "libelle": "Tenue de la comptabilité"}
    assert set(liste["descriptions_apps"]) == set(liste["applications"])
    pid = par_nom(client, h, "Atelier Démo")["id"]
    r = client.patch(f"/api/admin/portefeuille/{pid}", json={"honoraires": FICHE, "effectif": 6}, headers=h)
    assert r.status_code == 200, r.text
    fiche = client.get(f"/api/admin/portefeuille/{pid}", headers=h).json()
    assert fiche["honoraires"]["interlocuteur"] == "M. Kouassi, gérant" and fiche["honoraires_mensuels"] == 100_000
    assert fiche["honoraires_calcul"]["h2027_mensuel"] == 65_000 and fiche["honoraires_calcul"]["cga_total"] == 86_000
    assert fiche["offre_2027"]["choisies"] == ["sellflow"] and fiche["offre_2027"]["total_2027"] == 60_000
    ligne = par_nom(client, h, "Atelier Démo")
    assert ligne["honoraires"]["groupes"]["compta"]["montant"] == 50_000 and ligne["effectif"] == 6
    r = client.patch(f"/api/admin/portefeuille/{pid}", json={"honoraires": {"missions": {"tva": {"coche": 1}}}}, headers=h)
    assert r.status_code == 422


def test_message_clair_si_la_migration_manque(client, h, monkeypatch):
    from app.supa import SupabaseError

    def absente(*a, **k):
        raise SupabaseError(404, 'relation "public.portefeuille" does not exist')
    monkeypatch.setattr(client.sb, "select", absente)
    r = client.get("/api/admin/portefeuille", headers=h)
    assert r.status_code == 503 and "20261217100000" in r.json()["detail"]

    def autre(*a, **k):
        raise SupabaseError(500, "timeout")
    monkeypatch.setattr(client.sb, "select", autre)
    assert client.get("/api/admin/portefeuille", headers=h).status_code == 502
