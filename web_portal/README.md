# KubeDock Web — standalone browser runtime

This package is an isolated, headless web application under `web_portal/`. It does not import PyQt5, start the desktop application, or depend on the desktop process injecting an SSH client. Existing desktop modules and the embedded `webapp/` remain untouched.

## Run locally

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r web_portal/requirements.txt
export KUBEDOCK_WEB_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn web_portal.app:app --host 127.0.0.1 --port 8765
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765), then paste the value of `KUBEDOCK_WEB_TOKEN` into the access-token dialog. The token must contain at least 32 characters. The health endpoint is public; all infrastructure APIs require the bearer token.

## Remote access

Use HTTPS whenever the service is reachable beyond loopback. One direct Uvicorn option is:

```bash
uvicorn web_portal.app:app --host 0.0.0.0 --port 8765 \
  --ssl-certfile /path/to/fullchain.pem \
  --ssl-keyfile /path/to/private-key.pem
```

A reverse proxy is also suitable when it terminates TLS and forwards the request scheme correctly. Configure Uvicorn `--proxy-headers --forwarded-allow-ips` to trust only the exact proxy IP addresses; do not trust arbitrary forwarded headers. Do not expose the service over plain HTTP on a LAN or public network.

## Container deployment

Build the standalone web image from the repository root:

```bash
docker build -f web_portal/Dockerfile -t kubedock-web web_portal
```

Run it with a persistent audit volume and the SSH account's verified known-hosts file. For direct TLS, override the image command and mount your certificate/key:

```bash
export KUBEDOCK_WEB_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
docker volume create kubedock-web-audit
docker run --rm --name kubedock-web \
  -p 8765:8765 \
  -e KUBEDOCK_WEB_TOKEN="$KUBEDOCK_WEB_TOKEN" \
  -v "$HOME/.ssh/known_hosts:/home/kubedock/.ssh/known_hosts:ro" \
  -v kubedock-web-audit:/home/kubedock/.kubedock \
  -v "$PWD/certs:/certs:ro" \
  kubedock-web uvicorn web_portal.app:app --host 0.0.0.0 --port 8765 \
  --ssl-certfile /certs/fullchain.pem --ssl-keyfile /certs/privkey.pem
```

For a reverse proxy, terminate TLS at the proxy and configure Uvicorn's `--proxy-headers --forwarded-allow-ips` with the exact trusted proxy address (never trust arbitrary forwarded headers). Do not expose the container's plain-HTTP port directly to untrusted networks.

## SSH trust and credentials

- SSH passwords and private keys are submitted only to establish a session and are not persisted by this application.
- Live SSH clients and credentials remain in server memory and are closed when a session is disconnected or the process exits.
- SSH host keys are checked against the server user's system `known_hosts` file using Paramiko's strict reject policy. Unknown keys are not automatically trusted.
- Before connecting, verify the host key fingerprint through a trusted channel, then add the verified key to the service account's `~/.ssh/known_hosts` file. Do not trust an unverified `ssh-keyscan` result.
- Use a dedicated least-privilege SSH account. Kubernetes and Docker permissions are inherited from that remote account.

## Optional configuration

| Variable | Purpose | Default |
|---|---|---|
| `KUBEDOCK_WEB_TOKEN` | Single-administrator bearer token (32+ characters) | unset |
| `KUBEDOCK_WEB_USERS` | JSON map of named tokens and roles; when set, replaces the single-token mode | unset |
| `KUBEDOCK_REMOTE_FILE_ROOT` | Restrict SFTP browsing to this absolute remote directory | remote user's home |
| `KUBEDOCK_WEB_ALLOW_SHELL` | Enable arbitrary remote command execution when set to `1` | disabled |
| `KUBEDOCK_WEB_AUDIT_DB` | Path to local SQLite operation metadata | `~/.kubedock/web_portal_audit.sqlite3` |
| `KUBEDOCK_AI_API_KEY` | API key for an OpenAI-compatible AI provider | unset |
| `KUBEDOCK_AI_MODEL` | Model identifier used by Ops Mind | unset |
| `KUBEDOCK_AI_BASE_URL` | OpenAI-compatible chat completions endpoint or API base URL | OpenAI API URL |

For multi-user role separation, set `KUBEDOCK_WEB_USERS` to a JSON object such as:

```json
{
  "admin": {"token": "GENERATE_A_UNIQUE_RANDOM_TOKEN_32_CHARS_OR_MORE", "role": "admin"},
  "operator": {"token": "ANOTHER_UNIQUE_RANDOM_TOKEN_32_CHARS_OR_MORE", "role": "operator"},
  "viewer": {"token": "A_THIRD_UNIQUE_RANDOM_TOKEN_32_CHARS_OR_MORE", "role": "viewer"}
}
```

Viewer tokens can inspect resources. Operator tokens can connect hosts and perform the confirmation-gated Kubernetes, Docker and file mutations. Admin tokens can also use the opt-in remote shell. Tokens are compared in constant time; the audit trail records the matched username. This is token-based role separation, not a full identity provider, SSO, user lifecycle or per-resource policy engine.

Arbitrary remote shell execution is deliberately disabled by default. Enabling it grants the authenticated token holder the shell permissions of the SSH account. Keep the token private and restrict network access.

## Implemented browser workflows

- **Overview:** live SSH sessions, host name, CPU count, uptime, memory and disk evidence.
- **Compute & SSH:** establish/disconnect multiple in-memory SSH sessions; inspect cross-platform host metrics, processes, services, ports, network, logs, packages and disks; terminate a process or manage services with confirmation; schedule administrator-only reboot/shutdown after exact-host confirmation.
- **Kubernetes:** query, inspect, register and delete kubeconfig contexts (admin-only for shared config changes); query pods, deployments, services, nodes, namespaces, events, ingresses, StatefulSets and DaemonSets; view pod logs; scale, restart and delete deployments; delete pods and supported namespaced resources; execute commands in pods; apply supported multi-document namespaced JSON/YAML manifests after server-side dry-run validation. Mutations to protected system namespaces are blocked.
- **Docker:** list containers, images, volumes and networks; inspect containers and view logs; create stopped containers; execute commands in containers; build, pull and remove images; start, stop, restart and remove containers; manage Compose projects; remove volumes/networks with explicit confirmation; inspect live Docker stats.
- **Remote files:** browse/search within the configured root, open/edit UTF-8 files up to 2 MB, upload/download files up to 8 MB, rename files, create folders and delete individual files. Every write, upload, rename, folder creation and delete requires a confirmation flag enforced by the server as well as the browser UI. Directory deletion is disabled. Existing symlinks are resolved and checked against the configured root.
- **Terminal:** opt-in interactive SSH shell streaming over an authenticated WebSocket plus a confirmed one-shot command runner. Both require an administrator token and explicit server-side shell enablement; actions are audited.
- **Ops Mind:** collect read-only host, Kubernetes and Docker evidence; optionally submit that evidence and an investigation question to a server-configured OpenAI-compatible provider; view the username-attributed local operation audit trail. AI output is advisory and never executes remediation.
- **Settings:** view the runtime's active security/configuration posture and select a per-user synchronized Midnight, Cyberpunk Neon or Rose Gold theme and persist the preferred Kubernetes context.

## API

The FastAPI schema is available at `/docs` on the local server. Authenticated endpoints use the `Authorization: Bearer <token>` header. The web client stores the token in the current browser tab's session storage and never writes it to local storage.

## Dependencies and licenses

The direct runtime dependencies are FastAPI (MIT), Pydantic (MIT), PyYAML (MIT), Uvicorn (BSD-3-Clause), websockets (BSD-3-Clause), and Paramiko (LGPL-2.1). Paramiko is already a KubeDock dependency. No proprietary frontend component or third-party browser runtime is introduced. Web CI resolves the complete dependency graph and runs `pip-licenses` through `web_portal/check_licenses.py`; unknown, unlicensed, or non-approved license families fail the workflow. This runtime license gate complements, but does not replace, a release SBOM and legal review.

## Current limitations — do not treat this as desktop feature parity

This is a functioning standalone infrastructure web slice, not yet a full replacement for every desktop workflow. In particular, cluster-wide Kubernetes operations and additional resource-specific mutations beyond the supported namespaced manifest set, full terminal emulator features such as terminal resize/ANSI rendering, SSO/identity-provider integration, per-resource authorization scopes, browser end-to-end tests have not been added. Theme and preferred context are stored per user in the local SQLite preferences database. The multi-user mode uses static role tokens rather than a full identity provider or user lifecycle. When Ops Mind AI analysis is invoked, collected host names, workload names, event text and command evidence are sent to the configured AI provider; configure a provider you trust and do not use the feature with sensitive evidence unless your data-handling requirements permit it.

No existing desktop files are modified by this web portal work. The existing embedded Web App remains available through the desktop application as before.
