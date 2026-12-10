"""Mise à jour du 9 décembre 2026 : moteur de ratios branché sur le calcul, et statuts « à compléter » / « validé »
qui ne doivent être ni repris automatiquement ni écrasés."""
import copy
import json
import math
from datetime import UTC, datetime, timedelta

from app import report
from conftest import EXEMPLE
from test_analyse_ratios import CLIENT_A
from test_api import ADMIN, auth, client, depot, tok, traiter  # noqa: F401 (fixtures)

REGLES = report.analyse_ratios  # module du moteur (patché dans un test)


def _moteur(settings):
    return report._load_engine(settings)[1]


def _donnees(**cr):
    """Copie de l'exemple de référence, avec des champs du compte de résultat remplacés (valeur, confiance 0,9)."""
    d = copy.deepcopy(EXEMPLE)
    for champ, valeur in cr.items():
        d["ia"]["compte_resultat"][champ] = {"valeur": valeur, "confiance": 0.9}
    return d


def _ratio(out, ratio):
    return next(r for r in out["ratios"] if r["ratio"] == ratio)


# ------------------------------------------------------------------ moteur de ratios : passage de l'extraction IA aux postes
def test_postes_depuis_ia_reprend_les_valeurs_de_l_exemple(settings):
    postes = report.postes_depuis_ia(_moteur(settings), EXEMPLE["ia"])
    for poste, attendu in CLIENT_A.items():
        assert math.isclose(postes[poste], attendu), poste
    assert "ventes_marchandises" not in postes  # absent de l'extraction : jamais inventé


def test_achats_additionnent_marchandises_et_matieres(settings):
    d = _donnees(cout_achats_matieres=10_000_000)
    assert report.postes_depuis_ia(_moteur(settings), d["ia"])["achats"] == 92_000_000


def test_valeur_de_confiance_faible_ecartee(settings):
    d = copy.deepcopy(EXEMPLE)
    d["ia"]["compte_resultat"]["chiffre_affaires_n1"]["confiance"] = 0.3
    out = report.analyser_ratios(_moteur(settings), d)
    assert _ratio(out, "evolution_ca")["zone"] == "non_evalue"


def test_analyse_de_l_exemple(settings):
    out = report.analyser_ratios(_moteur(settings), EXEMPLE)
    assert len(out["ratios"]) == 20
    assert out["verdict"] == "bancable" and out["ratios_signature_respectes"] == 3 and out["capacite_endettement"] == 0.0
    assert out["referentiel"] == "2026-12-09"
    json.dumps(out, allow_nan=False)  # rangé tel quel dans la colonne JSON de Postgres


def test_capacite_de_remboursement_infinie_reste_serialisable(settings):
    perte = _donnees(charges_exploitation_autres=60_000_000)  # exercice en perte : aucune CAFG pour rembourser
    out = report.analyser_ratios(_moteur(settings), perte)
    capa = _ratio(out, "bceao_capacite_remboursement")
    assert capa["valeur"] is None and capa["infini"] is True and capa["zone"] == "corriger"
    assert out["verdict"] == "pas_encore_bancable"
    json.dumps(out, allow_nan=False)


def test_tva_exoneree_calcule_les_delais_hors_taxe(settings):
    M = _moteur(settings)
    normal = _ratio(report.analyser_ratios(M, EXEMPLE), "delai_clients")["valeur"]
    d = copy.deepcopy(EXEMPLE)
    d["formulaire"]["tva_exoneree"] = True
    exonere = _ratio(report.analyser_ratios(M, d), "delai_clients")["valeur"]
    assert math.isclose(exonere / normal, 1.18)


# ------------------------------------------------------------------ branchement dans le calcul et le traitement
def test_compute_expose_l_analyse(settings):
    faits = report.compute(settings, EXEMPLE)
    assert faits["analyse_ratios"]["verdict"] == "bancable"
    assert faits["score_performance"] == 50  # le rapport actuel est inchangé


def test_analyse_en_panne_n_arrete_pas_le_rapport(settings, monkeypatch):
    def boum(*a, **k):
        raise RuntimeError("panne simulée")
    monkeypatch.setattr(REGLES, "analyser", boum)
    faits = report.compute(settings, EXEMPLE)
    assert faits["analyse_ratios"] is None and faits["score_performance"] == 50


def test_traitement_range_l_analyse_dans_le_dossier(client, tok):
    job = depot(client, tok).json()["job_id"]
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
    analyse = client.sb.tables["rapports"][0]["donnees"]["analyse_ratios"]
    assert analyse["verdict"] == "bancable" and len(analyse["ratios"]) == 20


# ------------------------------------------------------------------ dossier en attente d'un conseiller
def _mettre_en_attente(client, tok, etape):
    job = depot(client, tok).json()["job_id"]
    row = client.sb.tables["rapports"][0]
    client.sb.rpc("journaliser", {"p_id": job, "p_etape": etape, "p_progression": 10,
                                  "p_evenement": {"etape": etape, "progression": 10, "message": "attente conseiller", "niveau": "",
                                                  "t": "2026-12-16T09:00:00+00:00"}})
    row["created_at"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()  # assez ancien pour paraître « interrompu »
    return job, row


def test_journaliser_conserve_les_statuts_d_attente(client, tok):
    for etape, statut in (("A_COMPLETER", "a_completer"), ("VALIDE", "valide")):
        _, row = _mettre_en_attente(client, tok, etape)
        assert row["etape"] == etape and row["statut"] == statut
        client.sb.tables["rapports"].clear()


def test_dossier_a_completer_n_est_jamais_traite(client, tok):
    for etape in ("A_COMPLETER", "VALIDE"):
        job, row = _mettre_en_attente(client, tok, etape)
        assert client.post(f"/api/diagnostics/{job}/traiter", headers=auth(tok)).json() == {"etat": "termine"}
        out = client.post("/api/worker", headers=auth("secret-cron-test")).json()
        assert out == {"traite": None, "interrompus": 0}
        assert row["etape"] == etape and row["tentatives"] == 0 and row["traitement_depuis"] is None
        assert client.llm.prompts == []  # aucune extraction lancée
        client.sb.tables["rapports"].clear()


def test_suivi_et_liste_conseiller_acceptent_les_nouveaux_statuts(client, tok):
    job, row = _mettre_en_attente(client, tok, "A_COMPLETER")
    j = client.get(f"/api/diagnostics/{job}/journal", headers=auth(tok))
    assert j.status_code == 200 and j.json()["termine"] and j.json()["statut"] == "A_COMPLETER" and not j.json()["reprendre"]
    assert client.get(f"/api/diagnostics/{job}", headers=auth(tok)).status_code == 200
    h = auth(client.post("/api/admin/login", json=ADMIN).cookies["ck_admin"])
    liste = client.get("/api/admin/diagnostics", headers=h)
    assert liste.status_code == 200 and "A_COMPLETER" in json.dumps(liste.json())
    assert client.get("/api/admin/diagnostics", params={"statut": "A_COMPLETER"}, headers=h).status_code == 200


def test_relance_par_un_conseiller_remet_le_dossier_en_traitement(client, tok):
    """« Générer le rapport » : retour en EN_ATTENTE (journaliser), puis traitement normal."""
    job, row = _mettre_en_attente(client, tok, "A_COMPLETER")
    client.sb.rpc("journaliser", {"p_id": job, "p_etape": "EN_ATTENTE", "p_progression": 5,
                                  "p_evenement": {"etape": "EN_ATTENTE", "progression": 5, "message": "relancé", "niveau": "",
                                                  "t": "2026-12-16T09:05:00+00:00"}})
    assert row["statut"] == "en_attente"
    assert traiter(client, tok, job)["statut"] == "ENVOYE"
