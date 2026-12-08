# KubeDock Web migration

This is a new, isolated implementation surface. Existing desktop modules, the embedded Web App, services, settings and packaging files are not modified.

## Current slice

- Standalone FastAPI ASGI entry point: web_portal.app:app
- Browser shell and responsive navigation surfaces for the major KubeDock domains.
- Health endpoint reports the actual runtime attachment state.
- No fabricated infrastructure inventory or connected-state data.

Run from the repository root:

    python -m pip install -r web_portal/requirements.txt
    uvicorn web_portal.app:app --host 127.0.0.1 --port 8765

Open http://127.0.0.1:8765.

## Architecture constraint

The existing AppServices composition root includes services whose operations are coupled to PyQt worker lifecycles. The embedded web server also expects the desktop process to inject its managed Paramiko SSH session and desktop bridge. Simply mounting that server in another process would not create a standalone web application.

The remaining migration must extract transport-independent service contracts and background jobs; create a headless runtime; add authentication, CSRF protection, authorization scopes, audit logging, rate limits and HTTPS controls; expose versioned APIs for SSH, Kubernetes, Docker, monitoring, remote files, terminal, AI/Ops Mind, settings and history; build browser modules against those APIs; preserve confirmation/RBAC/protected-namespace safeguards; and add API, integration and browser tests across supported operating systems.

## Dependency licensing

The initial server uses FastAPI (MIT) and Uvicorn (BSD-3-Clause). No proprietary frontend component is introduced. Verify exact package and transitive dependency licenses before adding dependencies.

## Security

Do not expose this preview server to an untrusted network. It currently has no user authentication or infrastructure-operation routes. The health endpoint does not expose credentials, cluster data or host inventory.
