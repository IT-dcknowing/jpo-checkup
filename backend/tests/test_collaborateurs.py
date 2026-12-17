"""Parcours JPO : collaborateurs créés par le super admin, attributions, espace du collaborateur, accès limités."""
import pytest
from app import collaborateurs as collab
from test_api import admin_headers, client  # noqa: F401 (fixtures)
from test_portefeuille import importer, par_nom

MDP = "un-mot-de-passe-solide"
H_COLLAB = {"X-Checkup": "1"}


@pytest.fixture
def h(client):
    return {**admin_headers(client), "X-Checkup": "1"}


def creer(client, h, identifiant="awa.kone", nom="Awa Koné", **over):
    r = client.post("/api/admin/jpo/collaborateurs", json={"identifiant": identifiant, "nom": nom, "mot_de_passe": MDP, **over}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def connecter(client, identifiant="awa.kone", mdp=MDP):
    """Session navigateur du collaborateur : seul son cookie, aucun cookie conseiller."""
    client.cookies.clear()
    return client.post("/api/admin/jpo/connexion", json={"identifiant": identifiant, "mot_de_passe": mdp})


def attribuer(client, h, ids, cid):
    r = client.post("/api/admin/jpo/attributions", json={"portefeuille_ids": ids, "collaborateur_id": cid}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ fonctions pures
def test_routes_ouvertes_au_collaborateur():
    pid = "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert collab.acces_route("GET", "/api/admin/portefeuille", {}) == (True, None)
    assert collab.acces_route("PATCH", "/api/admin/portefeuille/{pid}", {"pid": pid}) == (True, pid)
    assert collab.acces_route("POST", "/api/admin/portefeuille/{pid}/analyse/montants", {"pid": pid}) == (True, pid)
    for m, g in (("POST", "/api/admin/portefeuille/import"), ("GET", "/api/admin/portefeuille.csv"), ("GET", "/api/admin/diagnostics"),
                 ("PUT", "/api/admin/tarifs"), ("GET", "/api/admin/chartes"), ("GET", "/api/admin/jpo/collaborateurs")):
        assert collab.acces_route(m, g, {}) == (False, None)
    assert collab.acces_route("GET", "/api/admin/portefeuille/{pid}", {"pid": "pas-un-id"}) == (False, None)


def test_validation_et_mot_de_passe_hache():
    ligne = collab.valider_creation({"identifiant": " Awa.Kone ", "nom": "Awa", "mot_de_passe": MDP, "noms_portefeuille": "Awa, AK"})
    assert ligne["identifiant"] == "awa.kone" and ligne["noms_portefeuille"] == ["Awa", "AK"]
    assert ligne["mot_de_passe"].startswith("scrypt$") and MDP not in ligne["mot_de_passe"]
    for mauvais in ({"identifiant": "a b", "nom": "x", "mot_de_passe": MDP}, {"identifiant": "abc", "nom": "", "mot_de_passe": MDP},
                    {"identifiant": "abc", "nom": "x", "mot_de_passe": "court"}):
        with pytest.raises(collab.Invalide):
            collab.valider_creation(mauvais)
    v = collab.valider_modification({"mot_de_passe": MDP + "2"}, 3)
    assert v["jeton_version"] == 4 and v["mot_de_passe"].startswith("scrypt$")
    assert collab.valider_modification({"actif": False}, 1)["jeton_version"] == 2
    assert "jeton_version" not in collab.valider_modification({"actif": True}, 1)
    assert len(collab.mot_de_passe_genere()) == 16


def test_correspondances_du_pre_remplissage():
    collabs = [{"id": "a", "nom": "Awa Koné", "noms_portefeuille": ["AWA"]}, {"id": "b", "nom": "Bamba", "noms_portefeuille": ["awa"]},
               {"id": "c", "nom": "Chantal", "noms_portefeuille": [], "actif": False}]
    clients = [{"id": "1", "collaborateur": "awa kone"}, {"id": "2", "collaborateur": "Awa"}, {"id": "3", "collaborateur": "BAMBA"},
               {"id": "4", "collaborateur": "Chantal"}, {"id": "5", "collaborateur": "Bamba"}]
    # « Awa » désigne deux collaborateurs : ignoré ; Chantal est désactivée ; 5 est déjà attribuée
    assert collab.correspondances(clients, collabs, {"5"}) == {"1": "a", "3": "b"}


# ------------------------------------------------------------------ super admin
def test_super_admin_cree_et_ne_renvoie_jamais_l_empreinte(client, h):
    c = creer(client, h)
    assert c["identifiant"] == "awa.kone" and "mot_de_passe" not in c and c["nb_entreprises"] == 0
    assert client.sb.tables["collaborateurs_jpo"][0]["mot_de_passe"].startswith("scrypt$")
    assert client.post("/api/admin/jpo/collaborateurs", json={"identifiant": "awa.kone", "nom": "X", "mot_de_passe": MDP}, headers=h).status_code == 409
    assert client.post("/api/admin/jpo/collaborateurs", json={"identifiant": "x", "nom": "X", "mot_de_passe": MDP}, headers=h).status_code == 422
    liste = client.get("/api/admin/jpo/collaborateurs", headers=h).json()
    assert [x["nom"] for x in liste["collaborateurs"]] == ["Awa Koné"] and "mot_de_passe" not in liste["collaborateurs"][0]
    assert len(client.get("/api/admin/jpo/mot-de-passe", headers=h).json()["mot_de_passe"]) == 16
    # aucune trace du mot de passe dans le journal
    assert not any(MDP in str(a) for a in client.sb.tables["audit_logs"])


def test_super_admin_restreint_par_variable(client, h):
    client.settings.jpo_super_admins = {"autre@dc-knowing.ci"}
    assert client.get("/api/admin/jpo/collaborateurs", headers=h).status_code == 403
    client.settings.jpo_super_admins = set()
    assert client.get("/api/admin/jpo/collaborateurs", headers=h).status_code == 200


def test_sans_connexion_tout_est_refuse(client):
    client.cookies.clear()
    assert client.get("/api/admin/jpo/collaborateurs").status_code == 401
    assert client.get("/api/admin/jpo/espace").status_code == 401
    assert client.get("/api/admin/portefeuille").status_code == 401


def test_attributions_et_pre_remplissage(client, h):
    importer(client, h)
    awa, ex = par_nom(client, h, "Atelier Démo"), par_nom(client, h, "Société Exemple SARL")
    a = creer(client, h, noms_portefeuille=["Awa"])
    b = creer(client, h, identifiant="bamba", nom="Bamba")
    r = client.post("/api/admin/jpo/attributions/pre-remplir", headers=h).json()
    assert r["pre_remplies"] == 1  # Atelier Démo : collaborateur « Awa » dans le fichier de suivi
    lignes = {c["raison_sociale"]: c for c in r["clients"]}
    assert lignes["Atelier Démo"]["attribution"]["collaborateur"] == "Awa Koné" and lignes["Société Exemple SARL"]["attribution"] is None
    r = attribuer(client, h, [ex["id"], awa["id"]], b["id"])  # réattribution à Bamba
    assert {c["raison_sociale"]: c["attribution"]["collaborateur"] for c in r["clients"] if c["attribution"]} == \
        {"Atelier Démo": "Bamba", "Société Exemple SARL": "Bamba"}
    assert next(x for x in r["collaborateurs"] if x["id"] == b["id"])["nb_entreprises"] == 2
    r = attribuer(client, h, [awa["id"]], None)
    assert next(c for c in r["clients"] if c["id"] == awa["id"])["attribution"] is None
    assert client.post("/api/admin/jpo/attributions", json={"portefeuille_ids": ["0f8fad5b-d9cb-469f-a165-70867728950e"],
                                                            "collaborateur_id": a["id"]}, headers=h).status_code == 404
    client.patch(f"/api/admin/jpo/collaborateurs/{a['id']}", json={"actif": False}, headers=h)
    assert client.post("/api/admin/jpo/attributions", json={"portefeuille_ids": [awa["id"]], "collaborateur_id": a["id"]}, headers=h).status_code == 409


# ------------------------------------------------------------------ espace du collaborateur
def test_parcours_du_collaborateur(client, h):
    importer(client, h)
    awa, ex = par_nom(client, h, "Atelier Démo"), par_nom(client, h, "Société Exemple SARL")
    c = creer(client, h)
    attribuer(client, h, [awa["id"]], c["id"])

    assert connecter(client, mdp="mauvais-mot-de-passe").status_code == 401
    assert connecter(client, identifiant="inconnu").status_code == 401
    r = connecter(client)
    assert r.status_code == 200 and r.json()["nom"] == "Awa Koné"
    esp = client.get("/api/admin/jpo/espace").json()
    assert [e["raison_sociale"] for e in esp["entreprises"]] == ["Atelier Démo"] and esp["entreprises"][0]["statut"] == "a_faire"
    assert ex["id"] in {x["id"] for x in esp["libres"]}

    # la liste du Parcours JPO ne montre que ses entreprises ; la page client de l'autre est fermée
    lst = client.get("/api/admin/portefeuille").json()
    assert [x["raison_sociale"] for x in lst["clients"]] == ["Atelier Démo"] and lst["role"] == "collaborateur" and not lst["super_admin"]
    assert client.get(f"/api/admin/portefeuille/{awa['id']}").status_code == 200
    assert client.get(f"/api/admin/portefeuille/{ex['id']}").status_code == 403
    assert client.get(f"/api/admin/portefeuille/{ex['id']}/fiche-description").status_code == 403

    # première saisie : check-up commencé ; l'auteur est le collaborateur
    r = client.patch(f"/api/admin/portefeuille/{awa['id']}", json={"secteur": "Commerce"}, headers=H_COLLAB)
    assert r.status_code == 200, r.text
    assert next(x for x in client.sb.tables["portefeuille"] if x["id"] == awa["id"])["maj_par"] == "collab:awa.kone"
    assert client.get("/api/admin/jpo/espace").json()["entreprises"][0]["statut"] == "en_cours"
    assert client.get(f"/api/admin/portefeuille/{awa['id']}/analyse").status_code == 200

    # sans l'en-tête de sécurité, une action est refusée (anti-CSRF)
    assert client.patch(f"/api/admin/portefeuille/{awa['id']}", json={"secteur": "X"}).status_code == 403

    # il prend une entreprise libre, la termine, la rend impossible à rendre si elle vient du super admin
    esp = client.post("/api/admin/jpo/espace/prendre", json={"portefeuille_id": ex["id"]}, headers=H_COLLAB).json()
    assert {e["raison_sociale"] for e in esp["entreprises"]} == {"Atelier Démo", "Société Exemple SARL"} and not esp["libres"]
    assert client.post("/api/admin/jpo/espace/prendre", json={"portefeuille_id": ex["id"]}, headers=H_COLLAB).status_code == 409
    esp = client.post(f"/api/admin/jpo/espace/{awa['id']}/statut", json={"statut": "termine"}, headers=H_COLLAB).json()
    assert esp["compte"] == {"a_faire": 1, "en_cours": 0, "termine": 1} and esp["entreprises"][-1]["raison_sociale"] == "Atelier Démo"
    assert client.post(f"/api/admin/jpo/espace/{awa['id']}/statut", json={"statut": "fini"}, headers=H_COLLAB).status_code == 422
    assert client.post(f"/api/admin/jpo/espace/{awa['id']}/rendre", headers=H_COLLAB).status_code == 403
    esp = client.post(f"/api/admin/jpo/espace/{ex['id']}/rendre", headers=H_COLLAB).json()
    assert ex["id"] in {x["id"] for x in esp["libres"]}

    # la route standard et les actions du super admin restent fermées
    for m, url in (("GET", "/api/admin/diagnostics"), ("GET", "/api/admin/chartes"), ("GET", "/api/admin/satisfaction"),
                   ("GET", "/api/admin/portefeuille.csv"), ("POST", "/api/admin/portefeuille/import"), ("GET", "/api/admin/jpo/collaborateurs"),
                   ("POST", "/api/admin/portefeuille")):
        assert client.request(m, url, json={}, headers=H_COLLAB).status_code == 401, url

    client.post("/api/admin/jpo/deconnexion", headers=H_COLLAB)
    client.cookies.clear()
    assert client.get("/api/admin/jpo/espace").status_code == 401


def test_nouveau_mot_de_passe_ou_desactivation_ferme_la_session(client, h):
    c = creer(client, h)
    jeton = connecter(client).cookies[collab.COOKIE]
    assert client.get("/api/admin/jpo/espace").status_code == 200
    client.patch(f"/api/admin/jpo/collaborateurs/{c['id']}", json={"mot_de_passe": MDP + "-2"}, headers=h)
    client.cookies.clear()
    client.cookies.set(collab.COOKIE, jeton, path="/api/admin")
    assert client.get("/api/admin/jpo/espace").status_code == 401
    assert connecter(client).status_code == 401 and connecter(client, mdp=MDP + "-2").status_code == 200
    client.patch(f"/api/admin/jpo/collaborateurs/{c['id']}", json={"actif": False}, headers=h)
    assert client.get("/api/admin/jpo/espace").status_code == 401
    assert connecter(client, mdp=MDP + "-2").status_code == 401


def test_suppression_libere_les_entreprises(client, h):
    importer(client, h)
    awa = par_nom(client, h, "Atelier Démo")
    c = creer(client, h)
    attribuer(client, h, [awa["id"]], c["id"])
    r = client.delete(f"/api/admin/jpo/collaborateurs/{c['id']}", headers=h)
    assert r.json() == {"ok": True, "entreprises_liberees": 1}
    assert not client.sb.tables["portefeuille_attributions"] and not client.sb.tables["collaborateurs_jpo"]
    assert client.delete(f"/api/admin/jpo/collaborateurs/{c['id']}", headers=h).status_code == 404


def test_trop_de_tentatives(client, h):
    creer(client, h)
    for _ in range(5):
        connecter(client, mdp="mauvais-mot-de-passe")
    assert connecter(client).status_code == 429


def test_conseiller_inchange(client, h):
    """Un conseiller voit tout le portefeuille comme avant, même si des collaborateurs existent."""
    importer(client, h)
    c = creer(client, h)
    attribuer(client, h, [par_nom(client, h, "Atelier Démo")["id"]], c["id"])
    lst = client.get("/api/admin/portefeuille", headers=h).json()
    assert len(lst["clients"]) == 2 and lst["role"] == "conseiller" and lst["super_admin"]
    assert "statut_checkup" not in lst["clients"][0]
