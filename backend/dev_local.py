"""Check-up 360 : démarrage LOCAL complet, sans toucher à Supabase de production.

  python dev_local.py             site + API + espace conseillers sur http://localhost:8000 (vraie IA Anthropic)
  python dev_local.py --faux-ia   idem, mais l'IA est remplacée par la sortie de l'exemple (sans clé, sans frais)
  python dev_local.py --test-ia   vérifie seulement la clé Anthropic et le modèle (un appel minimal, quelques centimes)

Ce qui est simulé en mémoire (perdu à l'arrêt) : la base, le stockage des fichiers, les comptes visiteurs (Supabase Auth)
et l'envoi d'e-mails. Ce qui est réel : l'API FastAPI, le moteur de calcul, le rendu Word et l'appel à Claude.
Le site local remplace config.js : il parle à ce serveur, jamais à Supabase.

Connexion visiteur : n'importe quel e-mail, puis le code 482913 (rien n'est envoyé).
Espace conseillers : http://localhost:8000/conseiller.html  (ADMIN_USER / ADMIN_PASSWORD du fichier .env).
"""

import argparse
import base64
import json
import sys
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

CODE_VISITEUR = "482913"


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=").decode()


def _jwt(uid: str, email: str, duree: int = 3600) -> str:
    """Jeton à la forme d'un JWT (supabase-js le décode) ; le serveur local le retrouve par sa valeur exacte."""
    now = int(time.time())
    return ".".join([_b64({"alg": "none", "typ": "JWT"}), _b64({"sub": uid, "email": email, "role": "authenticated", "aud": "authenticated",
                                                                 "iat": now, "exp": now + duree, "jti": uuid.uuid4().hex}), "local"])


def _session(uid: str, email: str) -> dict:
    token = _jwt(uid, email)
    return {"access_token": token, "token_type": "bearer", "expires_in": 3600, "expires_at": int(time.time()) + 3600,
            "refresh_token": uuid.uuid4().hex,
            "user": {"id": uid, "aud": "authenticated", "role": "authenticated", "email": email, "email_confirmed_at": "2026-12-10T00:00:00Z",
                     "app_metadata": {"provider": "email"}, "user_metadata": {}, "created_at": "2026-12-10T00:00:00Z"}}


class _IAExemple:
    """IA remplacée par la sortie de l'exemple de référence (--faux-ia)."""

    def __init__(self) -> None:
        exemple = json.loads((BACKEND.parent / "exemple_entree.json").read_text(encoding="utf-8"))
        self.payload = exemple["ia"]

    def complete_validated(self, system, user, validate):
        return validate(self.payload), "exemple/faux-ia"


def tester_ia() -> int:
    """Un appel minimal à l'API avec le modèle configuré : prouve la clé, le modèle, l'effort et le délai."""
    from app.config import Settings
    from app.llm import AnthropicClient, LLMAuthError, LLMError

    s = Settings()
    if not s.anthropic_api_key:
        print("ANTHROPIC_API_KEY est vide : renseignez-la dans le fichier .env (voir .env.example), puis relancez.")
        return 2
    print(f"Modèle(s) : {', '.join(s.anthropic_models)} · effort : {s.anthropic_effort} · max_tokens : {s.anthropic_max_tokens}")
    debut = time.monotonic()
    try:
        out, modele = AnthropicClient(s).complete_validated('Réponds uniquement par l\'objet JSON {"ok": true}.', "Test de connexion.",
                                                           lambda d: d)
    except LLMAuthError as e:
        print(f"ÉCHEC : {e}")
        return 1
    except LLMError as e:
        print(f"ÉCHEC : {e}")
        return 1
    print(f"OK : {modele} a répondu {out} en {time.monotonic() - debut:.1f} s.")
    return 0


def creer_app(faux_ia: bool):
    from app.config import get_settings
    from app.llm import make_llm_client
    from app.main import create_app
    from fake_supabase import FakeSupabase
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse, Response
    from starlette.routing import Mount

    s = get_settings()
    sb = FakeSupabase()
    app = create_app(s, llm=_IAExemple() if faux_ia else make_llm_client(s), sb=sb)

    def utilisateur(email: str) -> dict:
        email = email.strip().lower()
        for u in sb.users.values():
            if u["email"] == email:
                return u
        uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, email))
        sb.tables["profiles"].append({"id": uid, "email": email, "nom": None, "entreprise": None, "telephone": None,
                                      "created_at": "2026-12-10T00:00:00+00:00"})
        return {"id": uid, "email": email}

    # ---- remplace config.js : le site parle à ce serveur (aucune adresse Supabase de production)
    @app.get("/config.js")
    def config_js(request: Request):
        base = f"{request.url.scheme}://{request.url.netloc}"
        cfg = {"apiBase": "/api", "mock": False, "supabaseUrl": base, "supabaseKey": "cle-locale-factice"}
        return Response("window.CHECKUP_CONFIG = " + json.dumps(cfg) + ";", media_type="application/javascript",
                        headers={"Cache-Control": "no-store"})

    # ---- Supabase Auth simulé (ce qu'utilise supabase-js : code par e-mail)
    @app.post("/auth/v1/otp")
    async def auth_otp(request: Request):
        corps = await request.json()
        print(f"  [code] connexion demandée pour {corps.get('email')} : le code est {CODE_VISITEUR} (aucun e-mail envoyé)")
        return {}

    @app.post("/auth/v1/verify")
    async def auth_verify(request: Request):
        corps = await request.json()
        if str(corps.get("token", "")).strip() != CODE_VISITEUR:
            return JSONResponse(status_code=403, content={"code": 403, "error_code": "otp_expired", "msg": "Token has expired or is invalid"})
        u = utilisateur(corps.get("email", ""))
        sess = _session(u["id"], u["email"])
        sb.users[sess["access_token"]] = u
        return sess

    @app.post("/auth/v1/token")
    async def auth_token(request: Request):
        raise HTTPException(401, "Session expirée")

    @app.get("/auth/v1/user")
    async def auth_user(request: Request):
        u = sb.get_user(request.headers.get("authorization", "")[7:])
        if not u:
            return JSONResponse(status_code=401, content={"code": 401, "msg": "invalid JWT"})
        return {"id": u["id"], "aud": "authenticated", "role": "authenticated", "email": u["email"], "app_metadata": {}, "user_metadata": {}}

    @app.post("/auth/v1/logout")
    async def auth_logout():
        return Response(status_code=204)

    # ---- Supabase Storage simulé : dépôt des fichiers par jeton signé
    @app.put("/storage/v1/object/upload/sign/{bucket}/{chemin:path}")
    async def stockage_depot(bucket: str, chemin: str, request: Request):
        form = await request.form()
        fichier = next((v for v in form.values() if hasattr(v, "read")), None)
        if fichier is None:
            raise HTTPException(400, "fichier absent")
        sb.upload(bucket, chemin, await fichier.read(), getattr(fichier, "content_type", None) or "application/octet-stream")
        return {"Key": f"{bucket}/{chemin}"}

    # ---- liens de téléchargement du rapport Word : servis par ce serveur (le vrai Supabase signe ses propres liens)
    sb.signed_url = lambda bucket, path, expires_in, download_name=None: (
        f"/storage/v1/object/sign/{bucket}/{path}?token=local" + (f"&download={download_name}" if download_name else ""))

    @app.get("/storage/v1/object/sign/{bucket}/{chemin:path}")
    async def stockage_lecture(bucket: str, chemin: str, download: str = ""):
        data = sb.storage.get(bucket, {}).get(chemin)
        if data is None:
            raise HTTPException(404, "objet introuvable")
        nom = download or chemin.rsplit("/", 1)[-1]
        return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{nom}"'})

    # le site statique doit rester la dernière route, sinon il masque les routes ci-dessus
    front = [r for r in app.router.routes if isinstance(r, Mount) and r.name == "front"]
    for r in front:
        app.router.routes.remove(r)
        app.router.routes.append(r)
    return app, s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--faux-ia", action="store_true", help="remplace l'IA par la sortie de l'exemple (sans clé)")
    ap.add_argument("--test-ia", action="store_true", help="vérifie seulement la clé Anthropic et le modèle")
    a = ap.parse_args()
    if a.test_ia:
        return tester_ia()

    import uvicorn

    app, s = creer_app(a.faux_ia)
    if not a.faux_ia and not s.anthropic_api_key:
        print("ANTHROPIC_API_KEY est vide : renseignez-la dans le fichier .env, ou lancez avec --faux-ia pour essayer sans IA.")
        return 2
    ia = "FAUX (sortie de l'exemple)" if a.faux_ia else f"{', '.join(s.anthropic_models)} · effort {s.anthropic_effort}"
    print(f"\n  Check-up 360 — LOCAL (base, stockage et e-mails simulés en mémoire)\n  IA : {ia}")
    print(f"  Site visiteur     : http://localhost:{a.port}/   (n'importe quel e-mail, code {CODE_VISITEUR})")
    print(f"  Espace conseillers: http://localhost:{a.port}/conseiller.html")
    print(f"  Comptes conseillers : {', '.join(s.admin_accounts) or 'aucun (voir ADMIN_USER / ADMIN_PASSWORD dans .env)'}\n")
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
