"""Client IA Anthropic (API directe, Claude Sonnet 5.5) : le vrai SDK `anthropic` tourne sur un transport HTTP simulé,
donc ces tests vérifient ce qui part réellement vers l'API (modèle, effort, absence de « temperature »)."""
import json

import anthropic
import httpx2
import pytest
from app.config import Settings
from app.llm import AnthropicClient, LLMAuthError, LLMError, OpenRouterClient, make_llm_client
from app.schemas import IAOutput
from conftest import EXEMPLE
from test_api import client  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def pas_d_attente(monkeypatch):
    """Les reprises automatiques du SDK ne dorment pas pendant les tests."""
    monkeypatch.setattr("anthropic._base_client.time.sleep", lambda _s: None)


def reponse(payload=None, *, texte=None, stop_reason="end_turn", blocs=None):
    texte = json.dumps(payload) if texte is None and payload is not None else texte
    content = blocs if blocs is not None else [{"type": "text", "text": texte or ""}]
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": content,
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 800},
    })


def erreur(code, type_="api_error", message="boom"):
    return httpx2.Response(code, json={"type": "error", "error": {"type": type_, "message": message}})


def client_simule(settings, handler):
    settings.anthropic_api_key = "sk-ant-test"
    sdk = anthropic.Anthropic(api_key="sk-ant-test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    return AnthropicClient(settings, client=sdk)


# ------------------------------------------------------------------ choix du fournisseur
def test_fournisseur_openrouter_sans_cle_anthropic(settings):
    assert settings.llm_provider == "openrouter"
    assert isinstance(make_llm_client(settings), OpenRouterClient)


def test_fournisseur_anthropic_des_que_la_cle_existe(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    s = Settings()
    assert s.llm_provider == "anthropic" and s.ia_cle_presente and s.ia_modeles == ["claude-sonnet-5-5"]
    assert s.anthropic_effort == "medium"
    assert isinstance(make_llm_client(s), AnthropicClient)


def test_fournisseur_openrouter_force(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    s = Settings()
    assert s.llm_provider == "openrouter" and not s.ia_cle_presente
    assert isinstance(make_llm_client(s), OpenRouterClient)


def test_effort_invalide_revient_a_medium(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_EFFORT", "n'importe quoi")
    assert Settings().anthropic_effort == "medium"
    monkeypatch.setenv("ANTHROPIC_EFFORT", "HIGH")
    assert Settings().anthropic_effort == "high"


def test_conformite_ia_avec_anthropic(monkeypatch, tmp_path):
    """Pas de modèle gratuit ni de collecte OpenRouter à signaler ; la clé manquante est, elle, signalée."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    s = Settings()
    assert s.problemes_ia() == [] and s.blocages_ia() == []
    assert "ANTHROPIC_API_KEY absente" in s.problemes_config()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert "ANTHROPIC_API_KEY absente" not in Settings().problemes_config()


def test_meta_annonce_le_modele_actif(settings, client):
    settings.anthropic_api_key, settings.llm_provider = "sk-ant-test", "anthropic"
    d = client.get("/api/meta").json()["diagnostic"]
    assert d["modeles"] == ["claude-sonnet-5-5"] and d["cle_ia"] is True


# ------------------------------------------------------------------ appel réel du SDK
def test_requete_sonnet_5_5_effort_moyen(settings):
    vus = []

    def handler(req):
        vus.append((req.headers, json.loads(req.content)))
        return reponse(EXEMPLE["ia"])

    out, modele = client_simule(settings, handler).complete_validated("SYSTEME", "UTILISATEUR", IAOutput.model_validate)
    assert modele == "claude-sonnet-5-5"
    assert out.compte_resultat.chiffre_affaires_ht.valeur == 125000000  # type: ignore[attr-defined]
    headers, body = vus[0]
    assert headers["authorization"] == "Bearer sk-ant-test" and len(vus) == 1
    assert body["model"] == "claude-sonnet-5-5" and body["output_config"] == {"effort": "medium"}
    assert body["system"] == "SYSTEME" and body["messages"] == [{"role": "user", "content": "UTILISATEUR"}]
    assert body["max_tokens"] == 16000
    for interdit in ("temperature", "top_p", "top_k", "thinking", "response_format"):
        assert interdit not in body  # Sonnet 5.5 refuse (400) les valeurs d'échantillonnage non par défaut et la désactivation de la réflexion


def test_espace_de_travail_envoye_en_entete(settings, monkeypatch):
    """Clé non rattachée à un espace : l'en-tête anthropic-workspace-id part avec chaque requête (sinon HTTP 400)."""
    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    s = Settings()
    assert s.anthropic_workspace_id == "wrkspc_test"
    vus = []
    sdk = AnthropicClient(s)
    import anthropic as sdk_mod
    sdk._client = sdk_mod.Anthropic(api_key="sk-ant-test", http_client=httpx2.Client(transport=httpx2.MockTransport(
        lambda r: (vus.append(r.headers.get("anthropic-workspace-id")), reponse(EXEMPLE["ia"]))[1])),
        default_headers={"anthropic-workspace-id": s.anthropic_workspace_id})
    sdk.complete_validated("s", "u", IAOutput.model_validate)
    assert vus == ["wrkspc_test"]


def test_effort_et_modele_configures(settings):
    settings.anthropic_effort, settings.anthropic_models = "high", ["claude-haiku-5-5"]
    corps = []
    client_simule(settings, lambda r: (corps.append(json.loads(r.content)), reponse(EXEMPLE["ia"]))[1]).complete_validated(
        "s", "u", IAOutput.model_validate)
    assert corps[0]["model"] == "claude-haiku-5-5" and corps[0]["output_config"] == {"effort": "high"}


def test_blocs_de_reflexion_ignores_et_texte_recolle(settings):
    brut = json.dumps(EXEMPLE["ia"])
    blocs = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "text", "text": "```json\n" + brut[:50]},
             {"type": "text", "text": brut[50:] + "\n```"}]
    out, _ = client_simule(settings, lambda r: reponse(blocs=blocs)).complete_validated("s", "u", IAOutput.model_validate)
    assert out.compte_resultat.chiffre_affaires_ht.valeur == 125000000  # type: ignore[attr-defined]


def test_json_invalide_relance_avec_le_message_d_erreur(settings):
    corps = []

    def handler(req):
        corps.append(json.loads(req.content))
        return reponse(texte="pas du json") if len(corps) == 1 else reponse(EXEMPLE["ia"])

    _, modele = client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert modele == "claude-sonnet-5-5" and len(corps) == 2
    relance = corps[1]["messages"]
    assert [m["role"] for m in relance] == ["user", "assistant", "user"]
    assert "invalide" in relance[2]["content"] and relance[1]["content"] == "pas du json"


def test_repli_sur_le_modele_suivant(settings):
    settings.anthropic_models = ["claude-sonnet-5-5", "claude-haiku-5-5"]
    vus = []

    def handler(req):
        modele = json.loads(req.content)["model"]
        vus.append(modele)
        return reponse(stop_reason="refusal", texte="") if modele == "claude-sonnet-5-5" else reponse(EXEMPLE["ia"])

    _, modele = client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert modele == "claude-haiku-5-5" and vus == ["claude-sonnet-5-5", "claude-haiku-5-5"]


def test_reponse_vide_passe_au_suivant_sans_insister(settings):
    settings.anthropic_models = ["a", "b"]
    vus = []

    def handler(req):
        modele = json.loads(req.content)["model"]
        vus.append(modele)
        return reponse(texte="", stop_reason="max_tokens") if modele == "a" else reponse(EXEMPLE["ia"])

    _, modele = client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert modele == "b" and vus == ["a", "b"]


def test_cle_refusee_arrete_tout(settings):
    settings.anthropic_models = ["a", "b"]
    vus = []

    def handler(req):
        vus.append(1)
        return erreur(401, "authentication_error", "invalid x-api-key")

    with pytest.raises(LLMAuthError, match="refusée"):
        client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert len(vus) == 1  # inutile d'essayer le modèle suivant


def test_erreur_serveur_une_reprise_puis_echec(settings):
    vus = []

    def handler(req):
        vus.append(1)
        return erreur(529, "overloaded_error", "Overloaded")

    with pytest.raises(LLMError, match="Tous les modèles"):
        client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert len(vus) == 2  # l'appel + 1 reprise du SDK (MAX_RETRIES)


def test_requete_refusee_400_passe_au_suivant(settings):
    settings.anthropic_models = ["a", "claude-sonnet-5-5"]

    def handler(req):
        if json.loads(req.content)["model"] == "a":
            return erreur(400, "invalid_request_error", "credit balance is too low")
        return reponse(EXEMPLE["ia"])

    _, modele = client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert modele == "claude-sonnet-5-5"


def test_budget_de_temps_epuise(settings, monkeypatch):
    settings.llm_budget = 20
    horloge = iter([0.0, 0.0, 15.0, 15.0, 15.0])  # le 2e passage trouve moins de 10 s de budget
    monkeypatch.setattr("app.llm.time.monotonic", lambda: next(horloge))
    corps = []

    def handler(req):
        corps.append(1)
        return reponse(texte="pas du json")

    with pytest.raises(LLMError, match="budget de temps"):
        client_simule(settings, handler).complete_validated("s", "u", IAOutput.model_validate)
    assert len(corps) == 1


def test_cle_absente_message_explicite(settings):
    with pytest.raises(LLMAuthError, match="ANTHROPIC_API_KEY"):
        AnthropicClient(settings).complete_validated("s", "u", IAOutput.model_validate)
