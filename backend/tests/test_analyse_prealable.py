"""Analyse préalable d'un client à partir de sa balance, de son grand livre ou de ses états financiers (données fictives)."""
import io
from datetime import date

import pytest
from app import analyse_prealable as ap
from app.supa import SupabaseError
from openpyxl import Workbook
from test_api import admin_headers, client  # noqa: F401 (fixtures)

M = 1_000_000
NOMS = {"101000": "Capital social", "521000": "Banque", "411000": "Clients", "701000": "Ventes de marchandises", "443100": "TVA facturée",
        "601000": "Achats de marchandises", "445200": "TVA récupérable", "401000": "Fournisseurs", "661000": "Rémunérations",
        "422000": "Personnel", "447100": "ITS retenu", "664000": "Charges sociales", "431000": "CNPS", "444100": "TVA due",
        "641200": "Patente", "647000": "Pénalités", "571000": "Caisse"}
OUVERTURE = [("101000", 0, 10 * M), ("521000", 10 * M, 0)]
# Écritures équilibrées d'un exercice fictif : (date, [(compte, débit, crédit)])
ECRITURES = [
    ("2025-01-31", [("411000", 118 * M, 0), ("701000", 0, 100 * M), ("443100", 0, 18 * M)]),
    ("2025-02-28", [("521000", 100 * M, 0), ("411000", 0, 100 * M)]),
    ("2025-03-31", [("601000", 40 * M, 0), ("445200", 7.2 * M, 0), ("401000", 0, 47.2 * M)]),
    ("2025-04-30", [("401000", 40 * M, 0), ("521000", 0, 40 * M)]),
    ("2025-05-31", [("661000", 20 * M, 0), ("422000", 0, 18 * M), ("447100", 0, 2 * M)]),
    ("2025-05-31", [("422000", 18 * M, 0), ("521000", 0, 18 * M)]),
    ("2025-06-15", [("447100", 1 * M, 0), ("521000", 0, 1 * M)]),
    ("2025-06-30", [("664000", 3 * M, 0), ("431000", 0, 3 * M)]),
    ("2025-07-15", [("431000", 3 * M, 0), ("521000", 0, 3 * M)]),
    ("2025-08-31", [("443100", 18 * M, 0), ("445200", 0, 7.2 * M), ("444100", 0, 10.8 * M)]),
    ("2025-09-15", [("444100", 6 * M, 0), ("521000", 0, 6 * M)]),
    ("2025-10-15", [("641200", 0.5 * M, 0), ("521000", 0, 0.5 * M)]),
    ("2025-11-15", [("647000", 0.2 * M, 0), ("521000", 0, 0.2 * M)]),
    ("2025-12-15", [("521000", 0.1 * M, 0), ("571000", 0, 0.1 * M)]),
]


def balance_csv(sans_ouverture=False) -> str:
    acc = {}
    for c, d, cr in OUVERTURE:
        acc.setdefault(c, [0, 0, 0, 0])[0:2] = [d, cr]
    for _, lignes in ECRITURES:
        for c, d, cr in lignes:
            a = acc.setdefault(c, [0, 0, 0, 0])
            a[2] += d
            a[3] += cr
    f = lambda x: str(round(x)) if x else ""  # noqa: E731
    out = ["BALANCE GENERALE AU 31/12/2025;;;;;;;", ";;Solde initial;;Mouvements;;Solde final;",
           "Compte;Intitulé;Débit;Crédit;Débit;Crédit;Débit;Crédit"]
    for c in sorted(acc):
        od, oc, md, mc = acc[c]
        s = od - oc + md - mc
        out.append(";".join([c, NOMS[c], f(od), f(oc), f(md), f(mc), f(max(s, 0)), f(max(-s, 0))]))
    out.append(";TOTAL GENERAL;;;;;;")
    return "\n".join(out) + "\n"


def grand_livre_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Grand livre 2025"
    ws.append(["Date", "Compte", "Libellé", "Débit", "Crédit"])
    for c, d, cr in OUVERTURE:
        ws.append([date(2025, 1, 1), c, "A nouveau", d or None, cr or None])
    for jour, lignes in ECRITURES:
        for c, d, cr in lignes:
            ws.append([date.fromisoformat(jour), c, NOMS[c], d or None, cr or None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def analyser(tmp_path, fichiers, contexte=None):
    chemins = []
    for nom, data in fichiers:
        p = tmp_path / nom
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        chemins.append((nom, p))
    return ap.analyser(chemins, contexte or {"effectif": 5})


def par_code(lignes, cle="code"):
    return {x[cle]: x for x in lignes}


# ------------------------------------------------------------------ lecture et calculs
def test_balance_six_colonnes_chiffres_et_impots(tmp_path):
    base = analyser(tmp_path, [("balance 2025.csv", balance_csv())])
    assert base["niveau"] == "balance" and base["mouvements"] and base["equilibre"] == {"ecart": 0, "ok": True}
    assert base["exercice"]["annee"] == 2025 and base["nb_comptes"] == len(NOMS)
    v = base["valeurs"]
    assert v["ca"] == 100 * M and v["achats"] == 40 * M and v["personnel"] == 23 * M and v["impots_taxes"] == 700_000
    assert v["resultat"] == 36_300_000 and v["tresorerie"] == 41_300_000 and v["creances_clients"] == 18 * M
    f = par_code(base["fiscal"])
    tva = f["tva"]
    assert (tva["theorique"], tva["comptabilise"], tva["paye"], tva["reste_du"]) == (10_800_000, 10_800_000, 6 * M, 4_800_000)
    assert tva["collectee"] == 18 * M and tva["deductible"] == 7_200_000
    assert (f["its"]["comptabilise"], f["its"]["paye"], f["its"]["reste_du"]) == (2 * M, 1 * M, 1 * M)
    assert (f["cnps"]["comptabilise"], f["cnps"]["reste_du"]) == (3 * M, 0)
    assert f["contributions"]["theorique"] == 560_000 and f["contributions"]["comptabilise"] == 0
    assert f["patente"]["comptabilise"] == 500_000
    assert par_code(base["anomalies"])["caisse_crediteur"]["montant"] == 100_000


def test_vue_declare_risques_et_plan(tmp_path):
    base = analyser(tmp_path, [("balance.csv", balance_csv())])
    v = ap.vue(base, {"declare": {"tva": 8 * M, "its": 2 * M}, "suivi": {"echeancier": "fait"}})
    f = par_code(v["fiscal"])
    assert f["tva"]["statut"] == "sous_declare" and f["tva"]["non_declare"] == 2_800_000
    assert f["its"]["statut"] == "conforme" and f["cnps"]["statut"] == "a_verifier"
    r = par_code(v["risques"])
    assert {"non_declare_tva", "reste_tva", "reste_its", "penalites", "caisse_crediteur", "fne_a_verifier", "estime_contributions"} <= set(r)
    assert r["reste_tva"]["niveau"] == "eleve" and v["risques"][0]["niveau"] == "eleve"
    p = par_code(v["plan"])
    assert p["declarations"]["statut"] == "a_faire" and p["echeancier"]["statut"] == "fait" and p["echeancier"]["auto"] == "a_faire"
    assert p["retenues"]["detail"].startswith("5 800 000 F") and p["ecritures"]["statut"] == "a_faire"
    assert [e["ordre"] for e in v["plan"]] == list(range(1, len(v["plan"]) + 1))
    assert v["kpi"]["reste_du_etat"] == 5_800_000 and v["kpi"]["non_declare"] == 2_800_000
    fiche = v["chiffres_fiche"]
    assert fiche["ca"] == 100 * M and fiche["tva_collectee"] == 18 * M and fiche["exercice"] == "2025" and "ca_fne" not in fiche


def test_fne_saisie_couverture_et_conformite(tmp_path):
    base = analyser(tmp_path, [("balance.csv", balance_csv())])
    ecart = ap.vue(base, {"fne_ca": 80 * M})
    assert ecart["fne"]["statut"] == "ecart" and ecart["fne"]["couverture_pct"] == 80.0
    assert par_code(ecart["risques"])["fne_ventes"]["montant"] == 20 * M and par_code(ecart["plan"])["fne"]["statut"] == "a_faire"
    ok = ap.vue(base, {"fne_ca": 99 * M})
    assert ok["fne"]["statut"] == "conforme" and par_code(ok["plan"])["fne"]["statut"] == "fait" and ok["chiffres_fiche"]["ca_fne"] == 99 * M


def test_export_fne_lu_comme_journal(tmp_path):
    fne = "Numéro;Date;Client;Montant HT;TVA;TTC\nF1;2025-01-05;Client A;60000000;10800000;70800000\nF2;2025-02-05;Client B;30000000;5400000;35400000\n"
    base = analyser(tmp_path, [("balance.csv", balance_csv()), ("export FNE 2025.csv", fne)])
    assert base["fne"]["journal_fne_ht"] == 90 * M
    v = ap.vue(base)
    assert v["fne"]["couverture_pct"] == 90.0 and v["fne"]["statut"] == "ecart"


def test_grand_livre_mois_sans_paiement(tmp_path):
    base = analyser(tmp_path, [("grand livre.xlsx", grand_livre_xlsx())])
    assert base["niveau"] == "grand_livre" and base["equilibre"]["ok"]
    assert base["exercice"]["debut"] == "2025-01-01" and base["exercice"]["fin"] == "2025-12-15" and base["exercice"]["annee"] == 2025
    assert base["valeurs"]["ca"] == 100 * M
    tva = par_code(base["fiscal"])["tva"]
    assert tva["paye"] == 6 * M and tva["reste_du"] == 4_800_000
    grilles = par_code(base["mois_payes"])
    assert grilles["tva"]["sans_paiement"] >= 2 and any(m["paye"] for m in grilles["tva"]["mois"])
    assert any(r["code"] == "mois_tva" for r in ap.vue(base)["risques"])


def test_balance_soldes_seuls_et_desequilibree(tmp_path):
    csv = "Compte;Libellé;Débit;Crédit\n411000;Clients;5000000;\n701000;Ventes;;3000000\n521000;Banque;;500000\n"
    base = analyser(tmp_path, [("balance.csv", csv)])
    assert not base["mouvements"] and any("soldes" in a for a in base["avertissements"])
    assert base["equilibre"]["ok"] is False and base["equilibre"]["ecart"] == 1_500_000
    tva = par_code(base["fiscal"])["tva"]
    assert tva["paye"] is None
    v = ap.vue(base)
    r = par_code(v["risques"])
    assert "balance_desequilibree" in r and "tresorerie" in r and "clients" in r


def test_etats_financiers_par_references():
    lec = ap.Lecture()
    vus = ap._lire_etats(lec, "etats.pdf", ["TA Ventes de marchandises 120 000 000 98 000 000", "XB CHIFFRE D'AFFAIRES 150 000 000",
                                            "RI Impôts et taxes 2 500 000", "XI RESULTAT NET (1 200 000)", "ZZ inconnu 5 000", "texte libre"])
    assert vus == 4 and lec.etats["XB"] == 150 * M and lec.etats["XI"] == -1_200_000
    lignes, v = ap._chiffres_etats(lec.etats)
    assert v["ca"] == 150 * M and v["impots_taxes"] == 2_500_000 and v["resultat"] == -1_200_000
    assert {x["code"] for x in lignes} >= {"ca", "impots_taxes", "resultat"}


def test_fichier_illisible_ou_vide(tmp_path):
    with pytest.raises(ap.AnalyseImpossible):
        analyser(tmp_path, [("notes.csv", "Nom;Ville\nA;Abidjan\n")])


def test_saisies_validees_et_fusionnees():
    s = ap.valider_saisies({"declare": {"tva": "1 200 000", "its": None}, "suivi": {"portail": "fait"}, "fne_ca": "5000000,4",
                            "ventes_exonerees": True, "note": "  vu au portail  "})
    assert s == {"declare": {"tva": 1_200_000, "its": None}, "suivi": {"portail": "fait"}, "fne_ca": 5_000_000, "ventes_exonerees": True,
                 "note": "vu au portail"}
    for mauvais in ({"declare": {"iss": 1}}, {"declare": {"tva": "abc"}}, {"declare": {"tva": -5}}, {"suivi": {"portail": "fini"}},
                    {"ventes_exonerees": "oui"}, {"note": 3}, {"autre": 1}, {"declare": []}, {"suivi": "x"}):
        with pytest.raises(ValueError):
            ap.valider_saisies(mauvais)
    with pytest.raises(ValueError):
        ap.valider_saisies([])
    assert ap.fusion_saisies({"declare": {"tva": 1}, "note": "a"}, {"declare": {"its": 2}, "note": "b"}) == {"declare": {"tva": 1, "its": 2}, "note": "b"}


def test_ventes_exonerees_sans_risque_tva_collectee(tmp_path):
    csv = balance_csv().replace("443100;TVA facturée;;;18000000;18000000;;", "443100;TVA facturée;;;9000000;9000000;;")
    base = analyser(tmp_path, [("balance.csv", csv)])
    assert "tva_collectee" in par_code(ap.vue(base)["risques"])
    assert "tva_collectee" not in par_code(ap.vue(base, {"ventes_exonerees": True})["risques"])


# ------------------------------------------------------------------ API
@pytest.fixture
def h(client):
    return {**admin_headers(client), "X-Checkup": "1"}


@pytest.fixture
def pid(client, h):
    r = client.post("/api/admin/portefeuille", json={"raison_sociale": "Atelier Fictif", "regime_fiscal": "Réel normal", "effectif": 4}, headers=h)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def deposer(client, h, url, fichiers):
    return client.post(url, files=[("fichiers", f) for f in fichiers], headers=h)


def test_api_depot_lecture_saisies(client, h, pid):
    url = f"/api/admin/portefeuille/{pid}/analyse"
    assert client.get(url, headers=h).json() == {"analyse": None, "exercices": []}
    assert client.patch(url, json={"fne_ca": 1}, headers=h).status_code == 404
    r = deposer(client, h, url, [("balance.csv", balance_csv().encode(), "text/csv")])
    assert r.status_code == 200, r.text
    a = r.json()["analyse"]
    assert a["enregistre"] and a["kpi"]["ca"] == 100 * M and a["fichiers"] == [{"nom": "balance.csv", "taille": len(balance_csv().encode())}]
    assert client.sb.tables["analyses_prealables"][0]["exercice"] == "2025"
    r = client.patch(url, json={"declare": {"tva": 8 * M}, "suivi": {"portail": "fait"}}, headers=h)
    assert r.status_code == 200 and par_code(r.json()["analyse"]["fiscal"])["tva"]["statut"] == "sous_declare"
    assert client.patch(url, json={"declare": {"tva": "x"}}, headers=h).status_code == 422
    # Un nouveau dépôt reprend les montants déclarés et le suivi déjà saisis
    r = deposer(client, h, url, [("grand livre.xlsx", grand_livre_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")])
    assert r.status_code == 200, r.text
    a = client.get(url, headers=h).json()["analyse"]
    assert a["niveau"] == "grand_livre" and a["saisies"]["declare"] == {"tva": 8 * M} and par_code(a["plan"])["portail"]["statut"] == "fait"
    assert client.get("/api/admin/portefeuille/inconnu/analyse", headers=h).status_code == 404


def test_api_refus_fichiers(client, h, pid):
    url = f"/api/admin/portefeuille/{pid}/analyse"
    assert deposer(client, h, url, []).status_code == 422
    assert deposer(client, h, url, [("balance.txt", b"x", "text/plain")]).status_code == 422
    assert deposer(client, h, url, [("faux.pdf", b"pas un pdf", "application/pdf")]).status_code == 422
    assert deposer(client, h, url, [("vide.csv", b"", "text/csv")]).status_code == 422
    r = deposer(client, h, url, [("notes.csv", b"Nom;Ville\nA;Abidjan\n", "text/csv")])
    assert r.status_code == 422 and "Aucun élément reconnu" in r.json()["detail"]
    trop = [(f"b{i}.csv", b"x", "text/csv") for i in range(client.settings.max_files + 1)]
    assert deposer(client, h, url, trop).status_code == 422


def test_api_sans_migration_analyse_affichee_non_enregistree(client, h, pid, monkeypatch):
    def panne(*a, **k):
        raise SupabaseError(404, "relation analyses_prealables does not exist")
    insert, select = client.sb.insert, client.sb.select
    monkeypatch.setattr(client.sb, "insert", lambda table, row: panne() if table == "analyses_prealables" else insert(table, row))
    monkeypatch.setattr(client.sb, "select", lambda table, params=None: panne() if table == "analyses_prealables" else select(table, params))
    url = f"/api/admin/portefeuille/{pid}/analyse"
    r = deposer(client, h, url, [("balance.csv", balance_csv().encode(), "text/csv")])
    assert r.status_code == 200, r.text
    assert r.json()["analyse"]["enregistre"] is False and "migration" in r.json()["avertissement"]
    r = client.get(url, headers=h)
    assert r.json()["analyse"] is None and "migration" in r.json()["avertissement"]


def test_api_essai_sans_client_puis_recalcul(client, h):
    r = deposer(client, h, "/api/admin/analyse", [("balance.csv", balance_csv().encode(), "text/csv")])
    assert r.status_code == 200, r.text
    a = r.json()["analyse"]
    assert a["enregistre"] is False and not client.sb.tables["analyses_prealables"]
    base = {k: a[k] for k in ("version", "niveau", "mouvements", "exercice", "sources", "avertissements", "equilibre", "chiffres", "valeurs",
                              "fiscal", "regime", "mois_payes", "fne", "anomalies", "nb_comptes")}
    r = client.post("/api/admin/analyse/vue", json={"base": base, "saisies": {"fne_ca": 99 * M}}, headers=h)
    assert r.status_code == 200 and r.json()["analyse"]["fne"]["statut"] == "conforme"
    assert client.post("/api/admin/analyse/vue", json={"base": {"version": 0}}, headers=h).status_code == 422
    assert client.post("/api/admin/analyse/vue", json={"base": base, "saisies": {"x": 1}}, headers=h).status_code == 422


def test_api_reserve_aux_conseillers(client):
    assert client.get("/api/admin/portefeuille/x/analyse").status_code in (401, 403)
    assert client.post("/api/admin/analyse", headers={"X-Checkup": "1"}).status_code in (401, 403)


def test_api_exercices_et_fiche_description(client, h, pid):
    url = f"/api/admin/portefeuille/{pid}/analyse"
    r = client.get(f"/api/admin/portefeuille/{pid}/fiche-description", headers=h)
    assert r.status_code == 200 and r.json()["annees"] == [] and r.json()["analyse"] is None and r.json()["ca_reference"] is None
    assert deposer(client, h, url, [("balance 2025.csv", balance_csv().encode(), "text/csv")]).status_code == 200
    assert client.patch(url, json={"declare": {"tva": 8 * M}, "suivi": {"fne": "fait"}}, headers=h).status_code == 200
    csv_2024 = balance_csv().replace("31/12/2025", "31/12/2024").replace("701000;Ventes de marchandises;;;;100000000;;100000000",
                                                                         "701000;Ventes de marchandises;;;;80000000;;80000000")
    r = deposer(client, h, url, [("balance 2024.csv", csv_2024.encode(), "text/csv")])
    a = r.json()["analyse"]
    assert a["exercice"]["annee"] == 2024 and a["saisies"] == {}  # rien n'est repris d'un autre exercice
    assert [x["exercice"] for x in r.json()["exercices"]] == ["2024", "2025"]
    a25 = client.get(url + "?exercice=2025", headers=h).json()["analyse"]
    assert a25["saisies"]["declare"] == {"tva": 8 * M}
    assert client.patch(url + "?exercice=2025", json={"fne_ca": 99 * M}, headers=h).json()["analyse"]["fne"]["statut"] == "conforme"
    assert client.patch(url + "?exercice=2019", json={"fne_ca": 1}, headers=h).status_code == 404
    f = client.get(f"/api/admin/portefeuille/{pid}/fiche-description", headers=h).json()
    assert f["client"]["raison_sociale"] == "Atelier Fictif" and [x["exercice"] for x in f["annees"]] == [2025, 2024]
    assert f["annees"][0]["ca"] == 100 * M and f["annees"][0]["evolution_ca_pct"] == 25.0 and f["annees"][0]["impots_payes"] == 10 * M
    assert f["ca_reference"] == {"montant": 100 * M, "exercice": 2025}
    assert f["analyse"]["exercice"]["annee"] == 2025 and f["situation"][0].startswith("Activité bénéficiaire")
    apps = {x["code"]: x for x in f["applications"]}
    assert set(apps) == {"comptaflow", "sellflow", "rhflow", "legalflow", "taskflow"} and apps["rhflow"]["utile_pour"]
    assert not any("FNE" in t for t in apps["sellflow"]["utile_pour"])  # étape FNE marquée faite
    assert f["applications"][0]["utile_pour"] and apps["sellflow"]["description"]


def test_situation_deficit_sans_dette():
    phrases = ap._situation({"ca": 1000, "resultat": -50, "reste_du_etat": 0, "non_declare": 0, "declarations_a_verifier": 1,
                             "risques_eleves": 0}, {"tresorerie": 10}, [{"code": "tva"}])
    assert phrases[0].startswith("Activité déficitaire") and any("Aucun impôt" in p for p in phrases) and any("1 impôt à comparer" in p for p in phrases)


# ------------------------------------------------------------------ pièces (ventes, achats, charges, paie) et montants saisis
VENTES = "Date;N° facture;Client;Montant HT;TVA;TTC\n15/01/2025;F001;Client A;40000000;7200000;47200000\n" \
         "15/06/2025;F002;Client B;60000000;10800000;70800000\n;;Total;100000000;18000000;118000000\n"
ACHATS = "Date;Fournisseur;HT;TVA\n10/02/2025;Fournisseur X;30000000;5400000\n"
CHARGES = "Date;Nature;Montant HT;TVA\n01/03/2025;Loyer;6000000;0\n01/04/2025;Electricité;1200000;216000\n01/05/2025;Carburant;800000;0\n"
PAIE = "Mois;Salarié;Salaire brut;ITS;CNPS\nJanvier;Salarié 1;12000000;900000;1500000\n"


def ecrire(tmp_path, nom, texte):
    p = tmp_path / nom
    p.write_text(texte, encoding="utf-8")
    return (nom, p)


def test_pieces_sans_balance(tmp_path):
    b = ap.analyser([ecrire(tmp_path, "ventes 2025.csv", VENTES), ecrire(tmp_path, "achats 2025.csv", ACHATS),
                     ecrire(tmp_path, "charges 2025.csv", CHARGES), ecrire(tmp_path, "livre de paie 2025.csv", PAIE)])
    assert b["niveau"] == "pieces" and b["exercice"]["annee"] == 2025 and b["equilibre"] is None
    assert {s["type"] for s in b["sources"]} == {"pieces_ventes", "pieces_achats", "pieces_charges", "pieces_salaires"}
    ch = {x["code"]: x for x in b["chiffres"]}
    assert ch["ca"]["montant"] == 100 * M and ch["ca"]["comptes"] == "fichier des ventes"  # la ligne Total n'est pas comptée
    assert ch["services"]["montant"] == 6 * M and ch["transports"]["montant"] == 800_000 and ch["autres_achats"]["montant"] == 1_200_000
    assert ch["personnel"]["montant"] == 12 * M and ch["total_charges"]["montant"] == 50 * M and ch["resultat"]["montant"] == 50 * M
    assert "tresorerie" not in ch and "capitaux_propres" not in ch  # inconnus : ni lus, ni saisis
    fi = {x["code"]: x for x in b["fiscal"]}
    assert fi["tva"]["comptabilise"] == 18 * M - 5_616_000 and fi["tva"]["paye"] is None and fi["tva"]["reste_du"] is None
    assert fi["its"]["comptabilise"] == 900_000 and fi["cnps"]["comptabilise"] == 1_500_000 and fi["contributions"]["comptabilise"] is None
    v = ap.vue(b, {"declare": {"tva": 10 * M}})
    assert v["kpi"]["reste_du_etat"] is None and v["kpi"]["non_declare"] == 2_384_000
    codes = {r["code"] for r in v["risques"]}
    assert "non_declare_tva" in codes and "cnps_absente" not in codes and "cnps_a_verifier" not in codes
    assert ap._situation(v["kpi"], v["valeurs"], v["fiscal"], "pieces")[1].endswith("lus dans les pièces n'apparaissent pas dans les déclarations saisies.")


def test_pieces_ttc_seul_et_salaires_sans_cnps(tmp_path):
    b = ap.analyser([ecrire(tmp_path, "Recettes.csv", "Date;Client;Montant TTC\n02/03/2024;A;11800000\n"),
                     ecrire(tmp_path, "salaires.csv", "Mois;Salarié;Brut\nMars;A;2000000\n")])
    assert b["valeurs"]["ca"] == 10 * M and any("TTC" in a for a in b["avertissements"])
    assert "cnps_a_verifier" in {r["code"] for r in ap.vue(b)["risques"]}


def test_pieces_avec_balance_comparees(tmp_path):
    b = ap.analyser([ecrire(tmp_path, "balance.csv", balance_csv()), ecrire(tmp_path, "ventes 2025.csv", VENTES.replace("60000000", "70000000"))])
    assert b["niveau"] == "balance" and b["pieces"]["ventes"]["ht"] == 110 * M
    r = {x["code"]: x for x in ap.vue(b)["risques"]}
    assert r["ventes_pieces"]["niveau"] == "eleve" and r["ventes_pieces"]["montant"] == 10 * M


def test_fichier_non_reconnu(tmp_path):
    with pytest.raises(ap.AnalyseImpossible, match="saisissez les montants"):
        ap.analyser([ecrire(tmp_path, "divers.csv", "Nom;Prénom\nA;B\n")])


def test_montants_saisis():
    m = ap.valider_montants({"exercice": "2024", "ca": "80 000 000", "achats": 30 * M, "salaires": "10000000", "charges_sociales": 1_600_000,
                             "tresorerie": "-500000", "tva_du": 5 * M, "tva_paye": 3 * M, "tva_reste": 2 * M, "its_paye": 700_000,
                             "benefices_du": 800_000, "cnps_reste": 400_000})
    b = ap.analyser_montants(m)
    assert b["niveau"] == "saisie" and b["exercice"]["annee"] == 2024 and b["montants"]["ca"] == 80 * M
    fi = {x["code"]: x for x in b["fiscal"]}
    assert (fi["tva"]["comptabilise"], fi["tva"]["paye"], fi["tva"]["reste_du"]) == (5 * M, 3 * M, 2 * M)
    assert fi["its"]["paye"] == 700_000 and fi["its"]["reste_du"] is None and fi["cnps"]["reste_du"] == 400_000
    assert fi["benefices"]["comptabilise"] == 800_000 and fi["tva"]["comptes"] == ap.SAISIE
    v = ap.vue(b)
    assert v["kpi"]["reste_du_etat"] == 2_400_000 and v["valeurs"]["tresorerie"] == -500_000
    assert v["valeurs"]["dettes_fiscales"] == 2 * M and v["valeurs"]["resultat"] == 80 * M - 30 * M - 11_600_000 - 800_000
    assert {"reste_tva", "tresorerie"} <= {r["code"] for r in v["risques"]}


@pytest.mark.parametrize("body,erreur", [
    ({"ca": 1}, "exercice"), ({"exercice": "1999", "ca": 1}, "exercice"), ({"exercice": "2024"}, "au moins un montant"),
    ({"exercice": "2024", "ca": "abc"}, "nombre attendu"), ({"exercice": "2024", "ca": -5}, "hors limites"),
    ({"exercice": "2024", "ca": 1, "pirate": 2}, "champs inconnus"), ([], "objet attendu")])
def test_montants_invalides(body, erreur):
    with pytest.raises(ValueError, match=erreur):
        ap.valider_montants(body)


def test_fiche_vierge():
    f = ap.fiche_vierge({"sellflow": {"prix_mensuel": 25_000}})
    assert f["vierge"] and len(f["annees"]) == 3 and f["analyse"]["chiffres"][0]["montant"] is None
    assert {x["code"] for x in f["applications"]} == {"comptaflow", "sellflow", "rhflow", "legalflow", "taskflow"}
    assert next(x for x in f["applications"] if x["code"] == "sellflow")["prix_mensuel"] == 25_000


def test_api_montants_et_fiche_vierge(client, h, pid):
    url = f"/api/admin/portefeuille/{pid}/analyse"
    assert client.post(url + "/montants", json={"exercice": "2024"}, headers=h).status_code == 422
    r = client.post(url + "/montants", json={"exercice": "2024", "ca": 50 * M, "achats": 20 * M}, headers=h)
    assert r.status_code == 200, r.text
    a = r.json()["analyse"]
    assert a["niveau"] == "saisie" and a["kpi"]["ca"] == 50 * M and a["montants"]["achats"] == 20 * M
    assert client.patch(url + "?exercice=2024", json={"declare": {"tva": 1 * M}}, headers=h).status_code == 200
    r = client.post(url + "/montants", json={"exercice": "2024", "ca": 60 * M}, headers=h)
    assert r.json()["analyse"]["kpi"]["ca"] == 60 * M and r.json()["analyse"]["saisies"]["declare"] == {"tva": 1 * M}  # déclaré gardé
    r = deposer(client, h, url, [("ventes 2025.csv", VENTES.encode(), "text/csv")])
    assert r.status_code == 200 and r.json()["analyse"]["niveau"] == "pieces"
    assert [x["exercice"] for x in r.json()["exercices"]] == ["2025", "2024"]
    f = client.get(f"/api/admin/portefeuille/{pid}/fiche-description", headers=h).json()
    assert [x["niveau"] for x in f["annees"]] == ["pieces", "saisie"] and f["ca_reference"] == {"montant": 100 * M, "exercice": 2025}
    v = client.get("/api/admin/fiche-description/vierge", headers=h)
    assert v.status_code == 200 and v.json()["vierge"] is True


# ------------------------------------------------------------------------------------------ détail et conseils
VENTES_DETAIL = ("Date;N° facture;Client;Produit;Montant HT;TVA\n01/02/2025;F1;Client A;Ciment;50000000;9000000\n"
                 "01/03/2025;F2;Client A;Fer;20000000;3600000\n01/04/2025;F3;Client B;Ciment;20000000;3600000\n"
                 "01/05/2025;F4;Clients comptant;Peinture;10000000;1800000\n")
ACHATS_DETAIL = "Date;Fournisseur;Désignation;HT;TVA\n10/02/2025;Usine X;Ciment;60000000;10800000\n12/03/2025;Usine Y;Fer;20000000;3600000\n"
CHARGES_DETAIL = ("Date;Nature;Montant HT\n01/03/2025;Loyer du magasin;6000000\n01/04/2025;Electricité;1200000\n"
                  "01/05/2025;Frais de scolarité des enfants du gérant;1500000\n")


def test_detail_et_conseils_pieces(tmp_path):
    b = ap.analyser([ecrire(tmp_path, "ventes 2025.csv", VENTES_DETAIL), ecrire(tmp_path, "achats 2025.csv", ACHATS_DETAIL),
                     ecrire(tmp_path, "charges 2025.csv", CHARGES_DETAIL), ecrire(tmp_path, "livre de paie 2025.csv", PAIE)])
    blocs = {x["code"]: x for x in b["detail"]}
    assert [x["code"] for x in b["detail"]] == ["ventes_produits", "ventes_clients", "depenses", "achats_articles", "achats_fournisseurs"]
    assert [(x["libelle"], x["part"]) for x in blocs["ventes_clients"]["lignes"]] == [("Client A", 70.0), ("Client B", 20.0), ("Clients comptant", 10.0)]
    assert blocs["ventes_produits"]["lignes"][0] == {"libelle": "Ciment", "montant": 70 * M, "part": 70.0}
    assert blocs["achats_fournisseurs"]["lignes"][0]["part"] == 75.0 and blocs["ventes_clients"]["total"] == 100 * M
    dep = [x["libelle"] for x in blocs["depenses"]["lignes"]]
    assert dep[:2] == ["Achats de marchandises", "Salaires bruts"] and "Loyer du magasin" in dep
    assert b["perso"] == {"total": 1_500_000, "nb": 1, "lignes": [{"libelle": "Frais de scolarité des enfants du gérant",
                                                                  "montant": 1_500_000, "source": "fichier des charges"}]}
    vu = ap.vue(b)
    codes = [c["code"] for c in vu["conseils"]]
    assert codes[0] == "separer_tresorerie" and "1 500 000 F" in vu["conseils"][0]["detail"]
    assert {"clients", "fournisseurs", "produit_phare", "marge", "fonds_de_commerce"} <= set(codes)
    assert next(c for c in vu["conseils"] if c["code"] == "clients")["titre"] == "Moins dépendre de Client A"
    assert next(c for c in vu["conseils"] if c["code"] == "depense_principale")["titre"].endswith("Loyer du magasin")
    assert "depenses_personnelles" in {r["code"] for r in vu["risques"]}
    assert len(codes) <= 8


def test_detail_balance_comptes_tiers(tmp_path):
    lignes = ["Compte;Intitulé;Débit;Crédit;Débit;Crédit;Débit;Crédit",
              "101000;Capital;;5000000;;;;5000000", "411100;Client Alpha;;;59000000;50000000;9000000;",
              "411200;Client Beta;;;59000000;59000000;;", "401100;Fournisseur Un;;;40000000;47200000;;7200000",
              "401200;Fournisseur Deux;;;11800000;11800000;;", "443100;TVA facturée;;;;18000000;;18000000",
              "445200;TVA récupérable;;;9000000;;9000000;", "521000;Banque;5000000;;109000000;51800000;62200000;",
              "571000;Caisse;;;;;;", "701100;Ventes de ciment;;;;70000000;;70000000", "706000;Prestations;;;;30000000;;30000000",
              "601000;Achats de marchandises;;;50000000;;50000000;", "622300;Loyer villa du gérant;;;3600000;;3600000;",
              "622200;Loyer du magasin;;;6000000;;6000000;", "4620;Compte courant associé;;;2000000;;2000000;"]
    b = ap.analyser([ecrire(tmp_path, "balance 2025.csv", "\n".join(["BALANCE 2025;;;;;;;", ";;Solde initial;;Mouvements;;Solde final;"] + lignes))])
    blocs = {x["code"]: x for x in b["detail"]}
    assert [x["libelle"] for x in blocs["ventes_produits"]["lignes"]] == ["Ventes de ciment", "Prestations"]
    assert blocs["ventes_clients"]["source"].startswith("comptes clients") and blocs["ventes_clients"]["lignes"][0]["part"] == 50.0
    assert blocs["achats_fournisseurs"]["lignes"][0]["libelle"] == "Fournisseur Un"
    assert b["perso"]["lignes"][0]["libelle"] == "Loyer villa du gérant" and b["valeurs"]["associes_debiteurs"] == 2 * M
    vu = ap.vue(b)
    sep = next(c for c in vu["conseils"] if c["code"] == "separer_tresorerie")
    assert "3 600 000 F" in sep["detail"] and "2 000 000 F" in sep["detail"]
    assert {"depenses_personnelles", "associes_debiteurs"} <= {r["code"] for r in vu["risques"]}


def test_conseils_de_fond_toujours_donnes(tmp_path):
    b = ap.analyser_montants(ap.valider_montants({"exercice": "2025", "ca": 50 * M, "achats": 20 * M, "tresorerie": 10 * M}))
    vu = ap.vue(b)
    codes = [c["code"] for c in vu["conseils"]]
    assert codes == ["fonds_de_commerce", "separer_tresorerie"] and b["detail"] == [] and b["perso"] is None
    assert vu["conseils"][1]["titre"].startswith("Garder séparés")
    v = ap.fiche_vierge({})["analyse"]
    assert {c["code"] for c in v["conseils"]} == {"fonds_de_commerce", "separer_tresorerie"} and len(v["detail"]) == 4
