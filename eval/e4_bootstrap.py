"""Set up a Relay project for E4 the way a customer would, on a local or CI gateway.

``prepare``: a throwaway account (device sign-in, as ``relay login`` does), its project, the
model key, the tools signing secret and a secret key. Writes ``RELAY_API_KEY`` and
``RELAY_TOOLS_SIGNING_SECRET`` for SIA to an env file (mode 600), and the account token to a
state file for ``push``. ``push``: uploads ``agents/sia-track.yaml`` with the tools URL filled in
and the prompt text (Relay calls SIA's signed ``GET /tools`` while doing so).

DEVELOPMENT ONLY - NOT SECURE FOR PRODUCTION: for a gateway started with
``RELAY_EMAIL_VERIFICATION=off`` and ``RELAY_ALLOW_PRIVATE_TOOLS_URLS=1``. Hosted, use the
``relay`` CLI with a real account and an https tools URL. Never prints a key or a secret.

    python eval/e4_bootstrap.py prepare --gateway http://127.0.0.1:8080 --env-out /tmp/e4/sia.env
    python eval/e4_bootstrap.py push --gateway http://127.0.0.1:8080 --tools-url http://127.0.0.1:8000/api/relay-tools
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

import httpx

AGENTS = Path(__file__).resolve().parent.parent / "agents"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _check(response: httpx.Response, what: str) -> dict:
    if response.status_code not in (200, 201):
        # The status only: bodies of these endpoints can carry keys.
        sys.exit(f"{what} failed: HTTP {response.status_code}")
    return response.json()


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def prepare(http: httpx.Client, env_out: Path, state: Path, model_key: str) -> None:
    email = f"e4-{secrets.token_hex(4)}@eval.invalid"
    password = secrets.token_urlsafe(24)
    start = _check(http.post("/v1/auth/device"), "device sign-in start")
    verify = http.post(
        "/v1/auth/device/verify",
        data={"code": start["user_code"], "email": email, "password": password, "create": "1"},
    )
    if verify.status_code >= 400:
        sys.exit(f"account creation failed: HTTP {verify.status_code}")
    login = _check(
        http.post("/v1/auth/device/token", json={"device_code": start["device_code"], "client_name": "e4"}),
        "device sign-in",
    )
    token, project = login["token"], login["project"]["id"]
    base = f"/v1/projects/{project}"
    _check(http.put(f"{base}/secrets/openai", json={"value": model_key}, headers=_auth(token)), "model key")
    signing = _check(http.post(f"{base}/tools-signing-secret", headers=_auth(token)), "signing secret")
    key = _check(http.post(f"{base}/keys", json={"kind": "secret", "name": "sia-e4"}, headers=_auth(token)), "key")
    _write_private(
        env_out,
        f"RELAY_API_KEY={key['key']}\nRELAY_TOOLS_SIGNING_SECRET={signing['signing_secret']}\n",
    )
    _write_private(state, json.dumps({"token": token, "project": project}))
    print(f"project ready; SIA settings written to {env_out}")


def push(http: httpx.Client, state: Path, tools_url: str) -> None:
    saved = json.loads(state.read_text(encoding="utf-8"))
    manifest = (AGENTS / "sia-track.yaml").read_text(encoding="utf-8").replace("${TOOLS_URL}", tools_url)
    prompt = (AGENTS / "sia-track.prompt.md").read_text(encoding="utf-8")
    pushed = _check(
        http.post(
            f"/v1/projects/{saved['project']}/agents",
            json={"manifest": manifest, "system_prompt": prompt},
            headers=_auth(saved["token"]),
        ),
        "agent push",
    )
    print(f"agent {pushed['agent_id']} pushed with tools: {', '.join(pushed['tools'])}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("prepare", "push"))
    parser.add_argument("--gateway", default="http://127.0.0.1:8080")
    parser.add_argument("--state", default="/tmp/relay-e4/state.json")
    parser.add_argument("--env-out", default="/tmp/relay-e4/sia.env")
    parser.add_argument("--tools-url", default="http://127.0.0.1:8000/api/relay-tools")
    parser.add_argument(
        "--model-key-env",
        default="E4_MODEL_KEY",
        help="Environment variable holding the model key to store in the project",
    )
    args = parser.parse_args()
    with httpx.Client(base_url=args.gateway, timeout=30) as http:
        if args.step == "prepare":
            model_key = os.environ.get(args.model_key_env, "")
            if not model_key:
                sys.exit(f"{args.model_key_env} is empty")
            prepare(http, Path(args.env_out), Path(args.state), model_key)
        else:
            push(http, Path(args.state), args.tools_url)


if __name__ == "__main__":
    main()
