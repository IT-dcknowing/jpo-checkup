"""Planning des obligations 2027 livré avec le rapport : rangé à côté du rapport, téléchargeable par le visiteur et par le conseiller,
effacé avec le dossier, et sans jamais bloquer le rapport s'il n'a pas pu être produit."""
import pytest
from app import report
from test_api import admin_headers, auth, client, depot, tok, traiter  # noqa: F401 (fixtures)

PREFIXE = "Planning_obligations_2027_"


def envoye(client, tok):
    """Dossier déposé avec un fichier, traité jusqu'à l'envoi : (identifiant, ligne en base)."""
    job = depot(client, tok).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    return job, next(r for r in client.sb.tables["rapports"] if r["id"] == job)


def chemins_planning(row):
    base = row["chemin_fichier"][: -len(".docx")]
    return f"{base}-planning.docx", f"{base}-planning.ics"


def test_le_planning_est_range_a_cote_du_rapport_et_annonce_au_visiteur(client, tok):
    job, row = envoye(client, tok)
    docx, ics = chemins_planning(row)
    stock = client.sb.storage["rapports"]
    assert stock[docx][:2] == b"PK" and b"BEGIN:VCALENDAR" in stock[ics] and b"BEGIN:VEVENT" in stock[ics]
    assert row["donnees"]["resume"]["planning"] > 0
    vue = client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()
    assert vue["planning_disponible"] is True and vue["rapport_disponible"] is True


def test_le_visiteur_telecharge_son_planning_et_son_agenda(client, tok):
    job, row = envoye(client, tok)
    r = client.get(f"/api/diagnostics/{job}/planning", headers=auth(tok))
    assert r.status_code == 200 and r.json()["format"] == "docx"
    assert chemins_planning(row)[0] in r.json()["url"]
    ics = client.get(f"/api/diagnostics/{job}/planning.ics", headers=auth(tok))
    assert ics.status_code == 200 and ics.headers["content-type"].startswith("text/calendar")
    assert f'filename="{PREFIXE}{row["reference"]}.ics"' in ics.headers["content-disposition"]
    assert ics.content.count(b"BEGIN:VEVENT") > 5 and ics.content.count(b"TRIGGER:-P7D") == ics.content.count(b"BEGIN:VEVENT")


def test_un_autre_visiteur_ne_voit_pas_le_planning(client, tok):
    job, _ = envoye(client, tok)
    autre = client.sb.add_user("autre@exemple.ci")
    assert client.get(f"/api/diagnostics/{job}/planning", headers=auth(autre)).status_code == 404
    assert client.get(f"/api/diagnostics/{job}/planning.ics", headers=auth(autre)).status_code == 404
    assert client.get(f"/api/diagnostics/{job}/planning").status_code == 401


def test_le_planning_est_efface_avec_les_donnees_du_visiteur(client, tok):
    envoye(client, tok)
    assert any(p.endswith("-planning.docx") for p in client.sb.storage["rapports"])
    assert client.delete("/api/me", headers=auth(tok)).json() == {"ok": True}
    assert client.sb.storage["rapports"] == {}


def test_un_rapport_sans_planning_n_en_annonce_pas(client, tok):
    """Rapport produit avant cette mise à jour : pas de planning, les routes répondent 404 sans rien casser."""
    job, row = envoye(client, tok)
    for chemin in chemins_planning(row):
        client.sb.storage["rapports"].pop(chemin)
    row["donnees"]["resume"].pop("planning")
    assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).json()["planning_disponible"] is False
    assert client.get(f"/api/diagnostics/{job}/planning", headers=auth(tok)).status_code == 404
    assert client.get(f"/api/diagnostics/{job}/planning.ics", headers=auth(tok)).status_code == 404


def test_une_panne_du_planning_ne_bloque_pas_le_rapport(client, tok, monkeypatch):
    def en_panne(*a, **k):
        raise RuntimeError("rendu du planning impossible")

    monkeypatch.setattr(report, "build_planning", en_panne)
    job = depot(client, tok).json()["job_id"]
    vue = traiter(client, tok, job)
    assert vue["statut"] == "ENVOYE" and vue["email_envoye"] is True and vue["rapport_disponible"] is True
    assert vue["planning_disponible"] is False
    assert not any("-planning" in p for p in client.sb.storage["rapports"])
    assert client.get(f"/api/diagnostics/{job}/planning", headers=auth(tok)).status_code == 404


def test_le_conseiller_ouvre_le_planning_du_dossier(client, tok):
    job, row = envoye(client, tok)
    h = admin_headers(client)
    r = client.get(f"/api/admin/diagnostics/{job}/planning", headers=h)
    assert r.status_code == 200 and chemins_planning(row)[0] in r.json()["url"]
    assert client.get(f"/api/admin/diagnostics/{job}", headers=h).json()["planning_disponible"] is True
    assert any(a["action"] == "lien_planning" for a in client.get(f"/api/admin/diagnostics/{job}", headers=h).json()["audit"])
    client.cookies.clear()  # le client de test garde le cookie de connexion du conseiller
    assert client.get(f"/api/admin/diagnostics/{job}/planning").status_code == 401


@pytest.mark.parametrize("route", ["/planning", "/planning.ics"])
def test_pas_de_planning_avant_la_validation_du_conseiller(client, tok, route):
    """Dossier à valider : le visiteur ne reçoit ni rapport ni planning, le conseiller peut relire le planning."""
    job = depot(client, tok).json()["job_id"]
    traiter(client, tok, job)
    row = next(r for r in client.sb.tables["rapports"] if r["id"] == job)
    row["donnees"]["validation_requise"] = True
    row["etape"], row["statut"], row["envoye_le"] = "TERMINE", "genere", None
    assert client.get(f"/api/diagnostics/{job}{route}", headers=auth(tok)).status_code == 404
    assert client.get(f"/api/admin/diagnostics/{job}/planning", headers=admin_headers(client)).status_code == 200
