# KubeDock Web — standalone browser runtime

This package is an isolated, headless web application under `web_portal/`. It does not import PyQt5, start the desktop application, or depend on the desktop process injecting an SSH client. Existing desktop modules and the embedded `webapp/` remain untouched.

## Set up Google sign-in

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), create an **OAuth client ID** of type **Web application** (configure the consent screen first if asked).
2. Under **Authorized JavaScript origins**, add every address you open the app at, for example `http://localhost`, `http://localhost:8765` and `https://localhost:8765`. No redirect URI or client secret is needed.
3. Set `KUBEDOCK_GOOGLE_CLIENT_ID` to the client ID and `KUBEDOCK_ALLOWED_EMAILS` to the addresses (or `@domain.com` entries) that may sign in. Both are required.

## Run locally

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r web_portal/requirements.txt
export KUBEDOCK_GOOGLE_CLIENT_ID="123-abc.apps.googleusercontent.com"
export KUBEDOCK_ALLOWED_EMAILS="you@gmail.com"
uvicorn web_portal.app:app --host 127.0.0.1 --port 8765
```

Open [http://localhost:8765](http://localhost:8765) and sign in. Use `localhost`, not `127.0.0.1`, so the address matches the Google origin. The server needs internet access to check Google's signing keys.

## Per-user data

Each user sees only their own saved hosts, live SSH sessions, preferences and operation history. These are stored in a SQLite file on the KubeDock machine (`KUBEDOCK_WEB_AUDIT_DB`). SSH passwords and private keys are never written to it. The browser keeps the sign-in session in local storage (no cookies) for up to eight hours.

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
export KUBEDOCK_GOOGLE_CLIENT_ID="123-abc.apps.googleusercontent.com"
export KUBEDOCK_ALLOWED_EMAILS="you@gmail.com"
docker volume create kubedock-web-audit
docker run --rm --name kubedock-web \
  -p 8765:8765 \
  -e KUBEDOCK_GOOGLE_CLIENT_ID -e KUBEDOCK_ALLOWED_EMAILS \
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
| `KUBEDOCK_GOOGLE_CLIENT_ID` | Google OAuth web client ID | required |
| `KUBEDOCK_ALLOWED_EMAILS` | Comma-separated addresses or `@domain.com` entries | required |
| `KUBEDOCK_REMOTE_FILE_ROOT` | Restrict SFTP browsing to this absolute remote directory | remote user's home |
| `KUBEDOCK_WEB_ALLOW_SHELL` | Enable arbitrary remote command execution when set to `1` | disabled |
| `KUBEDOCK_WEB_AUDIT_DB` | Path to the local SQLite file (hosts, sessions, preferences, history) | `~/.kubedock/web_portal_audit.sqlite3` |
| `KUBEDOCK_AI_API_KEY` | API key for an OpenAI-compatible AI provider | unset |
| `KUBEDOCK_AI_MODEL` | Model identifier used by Ops Mind | unset |
| `KUBEDOCK_AI_BASE_URL` | OpenAI-compatible chat completions endpoint or API base URL | OpenAI API URL |

Arbitrary remote shell execution is deliberately disabled by default. Enabling it grants the signed-in user the shell permissions of the SSH account. Every allowed user gets it for their own SSH sessions.

## Implemented browser workflows

- **Overview:** live SSH sessions, host name, CPU count, uptime, memory and disk evidence.
- **Compute & SSH:** establish/disconnect multiple in-memory SSH sessions; inspect cross-platform host metrics, processes, services, ports, network, logs, packages and disks; terminate a process or manage services with confirmation; schedule reboot/shutdown after exact-host confirmation.
- **Kubernetes:** query, inspect, register and delete kubeconfig contexts; query pods, deployments, services, nodes, namespaces, events, ingresses, StatefulSets and DaemonSets; view pod logs; scale, restart and delete deployments; delete pods and supported namespaced resources; execute commands in pods; apply supported multi-document namespaced JSON/YAML manifests after server-side dry-run validation. Mutations to protected system namespaces are blocked.
- **Docker:** list containers, images, volumes and networks; inspect containers and view logs; create stopped containers; execute commands in containers; build, pull and remove images; start, stop, restart and remove containers; manage Compose projects; remove volumes/networks with explicit confirmation; inspect live Docker stats.
- **Remote files:** browse/search within the configured root, open/edit UTF-8 files up to 2 MB, upload/download files up to 8 MB, rename files, create folders and delete individual files. Every write, upload, rename, folder creation and delete requires a confirmation flag enforced by the server as well as the browser UI. Directory deletion is disabled. Existing symlinks are resolved and checked against the configured root.
- **Terminal:** opt-in interactive SSH shell streaming over an authenticated WebSocket plus a confirmed one-shot command runner. Both require explicit server-side shell enablement; actions are audited.
- **Ops Mind:** collect read-only host, Kubernetes and Docker evidence; optionally submit that evidence and an investigation question to a server-configured OpenAI-compatible provider; view the username-attributed local operation audit trail. AI output is advisory and never executes remediation.
- **Settings:** view the runtime's active security/configuration posture and select a per-user synchronized Midnight, Cyberpunk Neon or Rose Gold theme and persist the preferred Kubernetes context.

## API

The FastAPI schema is available at `/docs` on the local server. Authenticated endpoints use the `Authorization: Bearer <session>` header, where the session ID is issued by the server after Google sign-in.

## Dependencies and licenses

The direct runtime dependencies are FastAPI (MIT), Pydantic (MIT), PyYAML (MIT), Uvicorn (BSD-3-Clause), websockets (BSD-3-Clause), and Paramiko (LGPL-2.1). Paramiko is already a KubeDock dependency. No proprietary frontend component or third-party browser runtime is introduced. Web CI resolves the complete dependency graph and runs `pip-licenses` through `web_portal/check_licenses.py`; unknown, unlicensed, or non-approved license families fail the workflow. This runtime license gate complements, but does not replace, a release SBOM and legal review.

## Current limitations — do not treat this as desktop feature parity

This is a functioning standalone infrastructure web slice, not yet a full replacement for every desktop workflow. In particular, cluster-wide Kubernetes operations and additional resource-specific mutations beyond the supported namespaced manifest set, full terminal emulator features such as terminal resize/ANSI rendering, SSO/identity-provider integration, per-resource authorization scopes, browser end-to-end tests have not been added. Theme and preferred context are stored per user in the local SQLite preferences database. There are no viewer or operator roles. When Ops Mind AI analysis is invoked, collected host names, workload names, event text and command evidence are sent to the configured AI provider; configure a provider you trust and do not use the feature with sensitive evidence unless your data-handling requirements permit it.

No existing desktop files are modified by this web portal work. The existing embedded Web App remains available through the desktop application as before.
