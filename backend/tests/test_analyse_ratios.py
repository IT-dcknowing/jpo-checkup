"""Tests du module analyse_ratios sur l'exemple Client_A du projet (exemple_entree.json)."""
import math

from app.analyse_ratios import analyser

M = 1_000_000
CLIENT_A = dict(
    ca=125 * M, ca_n1=118 * M, achats=82 * M, personnel=18 * M, autres_charges=14 * M,
    dotations=3.5 * M, charges_financieres=3.2 * M, produits_financiers=0.15 * M, impot_resultat=3 * M,
    immobilisations=35 * M, stocks=15 * M, creances_clients=31 * M, autres_creances=3 * M,
    tresorerie_actif=4.5 * M, capitaux_propres=42 * M, dettes_financieres=26 * M,
    dettes_fournisseurs=9 * M, dettes_fiscales_sociales=5.5 * M, tresorerie_passif=6 * M,
)


def _r(a, i):
    return next(r for r in a.ratios if r.ratio == i)


def test_client_a_bceao():
    a = analyser(CLIENT_A)
    assert _r(a, "bceao_resultat_net").valeur == 1.45 * M
    assert math.isclose(_r(a, "bceao_liquidite_generale").valeur, 53.5 / 20.5)
    assert math.isclose(_r(a, "bceao_capacite_remboursement").valeur, 26 / 4.95)
    assert _r(a, "bceao_capacite_remboursement").zone == "corriger"
    assert math.isclose(_r(a, "bceao_autonomie_financiere").valeur, 100 * 42 / 88.5)
    assert a.ratios_signature_respectes == 3
    assert a.verdict == "bancable"
    assert a.capacite_endettement == 0.0


def test_client_a_structure():
    a = analyser(CLIENT_A)
    assert _r(a, "fonds_roulement").valeur == 33 * M
    assert _r(a, "tresorerie_nette").valeur == -1.5 * M
    assert "découvert" in _r(a, "tresorerie_nette").commentaire
    assert _r(a, "bfr_jours").zone == "corriger"
    assert _r(a, "delai_clients").zone == "surveiller"


def test_perte_donne_pas_encore_bancable():
    p = dict(CLIENT_A, autres_charges=30 * M)
    assert analyser(p).verdict == "pas_encore_bancable"


def test_donnee_manquante():
    p = dict(CLIENT_A, ca_n1=None)
    r = _r(analyser(p), "evolution_ca")
    assert r.zone == "non_evalue" and "entretien" in r.commentaire
