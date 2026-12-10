"""Clients IA : API Anthropic en direct (Claude Sonnet 5.5) ou OpenRouter, avec repli automatique entre modèles."""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import ValidationError

from .config import Settings

log = logging.getLogger("jpo.llm")
T = TypeVar("T")


class LLMError(Exception):
    """Aucun modèle n'a fourni de réponse exploitable."""


class LLMAuthError(LLMError):
    """Clé absente ou refusée : inutile d'essayer les autres modèles."""


class _Transient(Exception):
    pass


class LLMClient(Protocol):
    def complete_validated(self, system: str, user: str, validate: Callable[[dict], T]) -> tuple[T, str]: ...


def parse_json_text(text: str) -> dict:
    """Extrait l'objet JSON d'une réponse (balises ```json, texte autour, etc.)."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    try:
        out = json.loads(t)
    except json.JSONDecodeError:
        i, j = t.find("{"), t.rfind("}")
        if i < 0 or j <= i:
            raise ValueError("aucun objet JSON dans la réponse") from None
        out = json.loads(t[i : j + 1])
    if not isinstance(out, dict):
        raise ValueError("la réponse n'est pas un objet JSON")
    return out


class OpenRouterClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.s = settings
        self.http = http or httpx.Client(timeout=settings.llm_timeout)
        self.sleep = sleep
        self._no_optional: set[str] = set()  # modèles qui refusent response_format / reasoning
        self._deadline: float | None = None  # fin de la part de temps du modèle en cours

    # ------------------------------------------------------------------ un appel HTTP
    def _payload(self, model: str, messages: list[dict]) -> dict:
        p: dict[str, Any] = {
            "model": model, "messages": messages, "temperature": 0, "max_tokens": self.s.llm_max_tokens,
            "provider": {"data_collection": self.s.llm_data_collection, "allow_fallbacks": True},
        }
        if model not in self._no_optional:
            p["response_format"] = {"type": "json_object"}
            p["reasoning"] = {"effort": "low", "exclude": True}
        return p

    def _call(self, model: str, messages: list[dict]) -> str:
        headers = {"Authorization": f"Bearer {self.s.openrouter_api_key}", "Content-Type": "application/json",
                   "X-Title": "DC-KNOWING JPO Diagnostic"}
        tries = len(self.s.llm_backoff) + 1
        for i in range(tries):
            try:
                timeout = self.s.llm_timeout
                if self._deadline:
                    reste = self._deadline - time.monotonic()
                    if reste < 5:
                        raise _Transient("part de temps du modèle épuisée")
                    timeout = min(timeout, reste)
                r = self.http.post(self.s.openrouter_url, headers=headers, json=self._payload(model, messages), timeout=timeout)
            except httpx.HTTPError as e:
                err = f"réseau ({type(e).__name__})"
            else:
                code = r.status_code
                if code == 200:
                    text = self._content(r)
                    if text:
                        return text
                    # réponse vide (souvent : tout le quota consommé en raisonnement) : inutile d'insister sur ce modèle
                    raise _Transient(f"réponse vide ({self._finish(r)})")
                elif code in (401, 403):
                    raise LLMAuthError(f"clé OpenRouter refusée (HTTP {code})")
                elif code in (400, 404, 422) and model not in self._no_optional:
                    self._no_optional.add(model)  # on réessaie sans response_format ni reasoning
                    log.info("%s : paramètres optionnels refusés, nouvel essai sans eux", model)
                    continue
                elif code == 402:
                    raise _Transient("crédits insuffisants (HTTP 402)")
                elif code in (408, 409, 425, 429) or code >= 500:
                    err = f"HTTP {code}"
                else:
                    raise _Transient(f"HTTP {code} {r.text[:200]}")
            if i < tries - 1:
                self.sleep(self.s.llm_backoff[i])
            else:
                raise _Transient(err)
        raise _Transient("échec")

    @staticmethod
    def _finish(r: httpx.Response) -> str:
        try:
            return str(r.json()["choices"][0].get("finish_reason") or "?")
        except (ValueError, KeyError, IndexError, TypeError):
            return "?"

    @staticmethod
    def _content(r: httpx.Response) -> str:
        try:
            msg = r.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            return ""
        content = msg.get("content")
        if isinstance(content, list):  # certains fournisseurs renvoient des blocs
            content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
        return (content or "").strip()

    # ------------------------------------------------------------------ chaîne de repli
    def complete_validated(self, system: str, user: str, validate: Callable[[dict], T]) -> tuple[T, str]:
        if not self.s.openrouter_api_key:
            raise LLMAuthError("OPENROUTER_API_KEY n'est pas renseignée (fichier backend/.env)")
        if self.s.production and (pb := self.s.blocages_ia()):
            # AUTORISER_MODELES_GRATUITS=0 : aucun envoi à un fournisseur qui conserverait les données
            raise LLMAuthError("configuration IA refusée en production : " + " ; ".join(pb))
        errors: list[str] = []
        debut = time.monotonic()
        for model in self.s.llm_models:
            if self.s.llm_budget:  # chaque modèle restant reçoit une part égale du budget restant
                reste = self.s.llm_budget - (time.monotonic() - debut)
                restants = len(self.s.llm_models) - self.s.llm_models.index(model)
                if reste < 10:
                    errors.append("budget de temps de l'analyse dépassé")
                    break
                self._deadline = time.monotonic() + reste / restants
            else:
                self._deadline = None
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            for _essai in range(2):  # essai initial + une relance avec le message d'erreur (spec §4.3)
                try:
                    text = self._call(model, messages)
                except _Transient as e:
                    errors.append(f"{model}: {e}")
                    break
                try:
                    return validate(parse_json_text(text)), model
                except (ValueError, ValidationError) as e:
                    detail = str(e)[:600]
                    errors.append(f"{model}: JSON invalide ({detail[:120]})")
                    messages = messages + [
                        {"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": f"Ta réponse est invalide : {detail}\nRéponds de nouveau uniquement par le JSON corrigé."},
                    ]
            log.warning("modèle %s abandonné, repli sur le suivant", model)
        raise LLMError("Tous les modèles ont échoué : " + " | ".join(errors))


class AnthropicClient:
    """API Anthropic en direct (SDK officiel). Modèle : ANTHROPIC_MODELS (défaut claude-sonnet-5-5), effort ANTHROPIC_EFFORT.

    Ni « temperature » ni « top_p » : Claude Sonnet 5.5 refuse (HTTP 400) toute valeur autre que celle par défaut.
    Ni « thinking » (désactivation = 400) ni « tool_choice » forcé. La réflexion adaptative est active par défaut ;
    seule la profondeur se règle (effort).
    """

    MAX_RETRIES = 1  # reprise automatique du SDK (réseau, 429, 5xx) : une seule, pour tenir dans le budget de temps

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self.s = settings
        self._client = client  # injectable (tests) ; sinon créé au premier appel

    def _sdk(self) -> Any:
        if self._client is None:
            import anthropic  # import tardif : le SDK n'est chargé que si ce fournisseur est actif

            entetes = {"anthropic-workspace-id": self.s.anthropic_workspace_id} if self.s.anthropic_workspace_id else None
            self._client = anthropic.Anthropic(api_key=self.s.anthropic_api_key, max_retries=self.MAX_RETRIES, default_headers=entetes)
        return self._client

    # ------------------------------------------------------------------ un appel API
    def _call(self, model: str, system: str, messages: list[dict], timeout: float) -> str:
        import anthropic

        try:
            resp = self._sdk().with_options(timeout=timeout, max_retries=self.MAX_RETRIES).messages.create(
                model=model, max_tokens=self.s.anthropic_max_tokens, system=system, messages=messages,
                output_config={"effort": self.s.anthropic_effort},
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise LLMAuthError(f"clé Anthropic refusée (HTTP {e.status_code})") from e
        except anthropic.APIStatusError as e:
            log.warning("%s : HTTP %s (request-id %s)", model, e.status_code, getattr(e, "request_id", None))
            raise _Transient(f"HTTP {e.status_code} {str(e.message)[:200]}") from e
        except anthropic.APIConnectionError as e:  # y compris le dépassement de délai
            raise _Transient(f"réseau ({type(e).__name__})") from e
        usage = getattr(resp, "usage", None)
        if usage is not None:  # coût suivi sans aucune donnée du visiteur
            log.info("%s : %s jetons en entrée, %s en sortie", model, getattr(usage, "input_tokens", "?"), getattr(usage, "output_tokens", "?"))
        if resp.stop_reason == "refusal":
            raise _Transient("réponse refusée par le modèle")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        if not text:
            raise _Transient(f"réponse vide ({resp.stop_reason})")  # souvent : max_tokens épuisé par le raisonnement
        return text

    # ------------------------------------------------------------------ chaîne de repli
    def complete_validated(self, system: str, user: str, validate: Callable[[dict], T]) -> tuple[T, str]:
        if not self.s.anthropic_api_key:
            raise LLMAuthError("ANTHROPIC_API_KEY n'est pas renseignée (variable Vercel ou fichier backend/.env)")
        errors: list[str] = []
        debut = time.monotonic()
        for model in self.s.anthropic_models:
            messages = [{"role": "user", "content": user}]
            for _essai in range(2):  # essai initial + une relance avec le message d'erreur (spec §4.3)
                timeout = self.s.llm_timeout
                if self.s.llm_budget:  # budget total de l'étape IA : la fonction Vercel s'arrête à 300 s
                    reste = self.s.llm_budget - (time.monotonic() - debut)
                    if reste < 10:
                        errors.append("budget de temps de l'analyse dépassé")
                        raise LLMError("Tous les modèles ont échoué : " + " | ".join(errors))
                    timeout = min(timeout, reste / (self.MAX_RETRIES + 1))
                try:
                    text = self._call(model, system, messages, timeout)
                except _Transient as e:
                    errors.append(f"{model}: {e}")
                    break
                try:
                    return validate(parse_json_text(text)), model
                except (ValueError, ValidationError) as e:
                    detail = str(e)[:600]
                    errors.append(f"{model}: JSON invalide ({detail[:120]})")
                    messages = messages + [
                        {"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": f"Ta réponse est invalide : {detail}\nRéponds de nouveau uniquement par le JSON corrigé."},
                    ]
            log.warning("modèle %s abandonné, repli sur le suivant", model)
        raise LLMError("Tous les modèles ont échoué : " + " | ".join(errors))


def make_llm_client(settings: Settings) -> LLMClient:
    """Fournisseur IA actif : API Anthropic dès que ANTHROPIC_API_KEY est renseignée, sinon OpenRouter."""
    return AnthropicClient(settings) if settings.llm_provider == "anthropic" else OpenRouterClient(settings)
