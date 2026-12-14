"""Authenticated REST API for the standalone KubeDock web application."""
from __future__ import annotations

import asyncio
import base64
from contextvars import ContextVar
import ipaddress
import json
import os
import posixpath
import re
import shlex
import sqlite3
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import auth
from .runtime import (
    NotConnected, RuntimeErrorBase, SSHRuntime, UnsafeOperation,
    json_command, safe_remote_path,
)

router = APIRouter(prefix="/api")
# The signed-in Google account ID. Empty means nobody, which owns nothing.
_CURRENT_USER: ContextVar[str] = ContextVar("kubedock_web_user", default="")
_CURRENT_ROLE: ContextVar[str] = ContextVar("kubedock_web_role", default="viewer")
runtime = SSHRuntime(owner=_CURRENT_USER.get)
_AUDIT_DB = Path(os.environ.get(
    "KUBEDOCK_WEB_AUDIT_DB",
    str(Path.home() / ".kubedock" / "web_portal_audit.sqlite3"),
))
_FILE_ROOT = os.environ.get("KUBEDOCK_REMOTE_FILE_ROOT", "").strip()
_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_ID_RE = re.compile(r"^[A-Fa-f0-9][A-Fa-f0-9_.:-]{0,127}$")


class ConnectRequest(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)
    password: str | None = Field(default=None, max_length=4096)
    private_key: str | None = Field(default=None, max_length=32768)
    passphrase: str | None = Field(default=None, max_length=4096)


class GoogleSignInRequest(BaseModel):
    credential: str = Field(min_length=20, max_length=8192)


class MachineRequest(BaseModel):
    alias: str = Field(default="", max_length=80)
    host: str = Field(min_length=1, max_length=253, pattern=r"^\S+$")
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)


class ConfirmRequest(BaseModel):
    confirm: bool = False


class ScaleRequest(ConfirmRequest):
    namespace: str = Field(default="default", min_length=1, max_length=63)
    replicas: int = Field(ge=0, le=1000)


class DockerImageRequest(ConfirmRequest):
    image: str = Field(min_length=1, max_length=256)


class ProcessTerminateRequest(BaseModel):
    pid: int = Field(gt=1)
    confirm_pid: int


class ServiceActionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    action: str
    confirm_target: str


class PowerActionRequest(BaseModel):
    action: str
    confirm_target: str
    confirm_phrase: str


class TerminalExecuteRequest(ConfirmRequest):
    command: str = Field(min_length=1, max_length=16000)


class DockerExecRequest(ConfirmRequest):
    command: str = Field(min_length=1, max_length=16000)


class DockerCreateRequest(ConfirmRequest):
    confirm_target: str = Field(min_length=1, max_length=256)
    image: str = Field(min_length=1, max_length=256)
    name: str | None = Field(default=None, max_length=128)
    ports: list[str] = Field(default_factory=list, max_length=50)
    environment: dict[str, str] = Field(default_factory=dict, max_length=100)


class DockerResourceRemoveRequest(ConfirmRequest):
    kind: str
    identifier: str
    confirm_target: str


class DockerComposeActionRequest(ConfirmRequest):
    project: str
    action: str
    confirm_target: str


class DockerBuildRequest(ConfirmRequest):
    image: str = Field(min_length=1, max_length=256)
    context_path: str = Field(min_length=1, max_length=4096)


class KubernetesApplyRequest(ConfirmRequest):
    manifest: dict[str, Any]


class KubernetesApplyYamlRequest(ConfirmRequest):
    manifest_yaml: str = Field(min_length=1, max_length=1_000_000)


class KubernetesResourceDeleteRequest(ConfirmRequest):
    namespace: str = Field(default="default", min_length=1, max_length=63)
    confirm_target: str = Field(min_length=1, max_length=512)


class KubernetesContextRequest(ConfirmRequest):
    context_name: str = Field(min_length=1, max_length=128)
    cluster: str = Field(min_length=1, max_length=128)
    user: str = Field(min_length=1, max_length=128)
    namespace: str = Field(default="default", min_length=1, max_length=63)


class KubernetesContextDeleteRequest(ConfirmRequest):
    context_name: str = Field(min_length=1, max_length=128)
    confirm_target: str = Field(min_length=1, max_length=128)


class KubernetesExecRequest(ConfirmRequest):
    namespace: str = Field(default="default", min_length=1, max_length=63)
    command: str = Field(min_length=1, max_length=16000)


class FileWriteRequest(ConfirmRequest):
    path: str = Field(min_length=1, max_length=4096)
    content: str = Field(max_length=2_000_000)


class PreferencesRequest(BaseModel):
    theme: str = Field(default="midnight", pattern=r"^(midnight|cyberpunk|rose-gold)$")
    kube_context: str = Field(default="", max_length=128)


class AIQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class FileUploadRequest(ConfirmRequest):
    path: str = Field(min_length=1, max_length=4096)
    content_base64: str = Field(max_length=11_200_000)


class FilePathRequest(ConfirmRequest):
    path: str = Field(min_length=1, max_length=4096)


class RenameRequest(ConfirmRequest):
    source: str = Field(min_length=1, max_length=4096)
    destination: str = Field(min_length=1, max_length=4096)


def _session_from_header(authorization: str | None) -> dict[str, str] | None:
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return auth.find_session(_AUDIT_DB, supplied)


def _require_https(request: Request) -> None:
    client_host = request.client.host if request.client else ""
    try:
        peer = ipaddress.ip_address(client_host)
    except ValueError:
        peer = None
    if request.url.scheme != "https" and not (peer and peer.is_loopback):
        raise HTTPException(403, "HTTPS is required for remote KubeDock access")


def _require_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    if not auth.is_configured():
        raise HTTPException(503, "Set KUBEDOCK_GOOGLE_CLIENT_ID and KUBEDOCK_ALLOWED_EMAILS on the web server")
    _require_https(request)
    user = _session_from_header(authorization)
    if user is None:
        raise HTTPException(401, "Sign in with Google to continue")
    # Each person works only with their own hosts, so they have full rights over them.
    request.state.username = user["sub"]
    request.state.role = "admin"
    request.state.email = user["email"]
    _CURRENT_USER.set(user["sub"])
    _CURRENT_ROLE.set("admin")


def _require_operator(
    request: Request, _: None = Depends(_require_token)
) -> None:
    if getattr(request.state, "role", "viewer") not in {"admin", "operator"}:
        raise HTTPException(403, "This action requires the operator role")


def _require_admin(
    request: Request, _: None = Depends(_require_token)
) -> None:
    if getattr(request.state, "role", "viewer") != "admin":
        raise HTTPException(403, "This action requires the administrator role")


def _connect_audit_db() -> sqlite3.Connection:
    _AUDIT_DB.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(_AUDIT_DB, timeout=5)
    try:
        os.chmod(_AUDIT_DB, 0o600)
    except OSError:
        pass  # Some mounted host folders do not support Unix permissions.
    return db


def _audit(connection_id: str, category: str, action: str, target: str,
           status: str, error_code: int | None = None) -> None:
    with _connect_audit_db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS operations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            connection_id TEXT NOT NULL, username TEXT NOT NULL DEFAULT 'single-admin', category TEXT NOT NULL,
            action TEXT NOT NULL, target TEXT NOT NULL,
            status TEXT NOT NULL, error_code INTEGER
        )""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(operations)")}
        if "username" not in columns:
            db.execute("ALTER TABLE operations ADD COLUMN username TEXT NOT NULL DEFAULT 'single-admin'")
        db.execute("""INSERT INTO operations
            (connection_id, username, category, action, target, status, error_code)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (connection_id[:64], _CURRENT_USER.get()[:128], category[:48],
             action[:64], target[:512], status, error_code))
        db.execute("DELETE FROM operations WHERE id NOT IN "
                   "(SELECT id FROM operations ORDER BY id DESC LIMIT 5000)")
        db.commit()


def _connection(connection_id: str):
    try:
        return runtime.get(connection_id)
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc


def _run(connection_id: str, command: str, timeout: int = 30) -> str:
    _connection(connection_id)
    try:
        result = runtime.execute(connection_id, command, timeout=timeout)
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    if result["exit_code"] != 0:
        raise HTTPException(502, result["stderr"].strip() or result["stdout"].strip() or "Remote command failed")
    return result["stdout"]


def _sftp(connection_id: str):
    try:
        return runtime.sftp(connection_id)
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc


def _resource_name(value: str) -> str:
    if not _NAME_RE.fullmatch(value or ""):
        raise HTTPException(400, "Invalid resource name")
    return value


def _remote_root(connection_id: str, sftp) -> str:
    if _FILE_ROOT:
        return sftp.normalize(_FILE_ROOT)
    return sftp.normalize(".")


def _safe_sftp_path(sftp, path: str, root: str, *, allow_missing: bool = False) -> str:
    candidate = safe_remote_path(path, root)
    try:
        # Resolve existing symlinks on the remote host before authorizing access.
        resolved = sftp.normalize(candidate)
        return safe_remote_path(resolved, root)
    except OSError:
        if not allow_missing:
            raise
        parent, name = posixpath.split(candidate)
        resolved_parent = safe_remote_path(sftp.normalize(parent or root), root)
        if not name or name in {".", ".."}:
            raise UnsafeOperation("Invalid destination path")
        return posixpath.join(resolved_parent, name)


_PROTECTED_NAMESPACES = {
    "kube-system", "kube-public", "kube-node-lease",
    "openshift", "openshift-apiserver", "openshift-etcd",
    "istio-system", "linkerd",
}


def _ensure_mutable_namespace(namespace: str) -> str:
    namespace = _resource_name(namespace)
    if namespace in _PROTECTED_NAMESPACES or namespace.startswith("openshift-"):
        raise HTTPException(403, "Operations on protected system namespaces are blocked")
    return namespace


@router.get("/health")
def health():
    # Keep the unauthenticated readiness endpoint free of infrastructure inventory
    # and authentication-configuration details.
    return {"status": "ok", "application": "KubeDock Web", "runtime": "standalone-ssh"}


def _machines_table(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS machines (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL,
        alias TEXT NOT NULL DEFAULT '', host TEXT NOT NULL, port INTEGER NOT NULL,
        username TEXT NOT NULL, last_used REAL NOT NULL,
        UNIQUE(owner, host, port, username))""")


def _save_machine(host: str, port: int, username: str, alias: str = "") -> None:
    """Remember a host for the signed-in user. Passwords and keys are never stored."""
    with _connect_audit_db() as db:
        _machines_table(db)
        db.execute("""INSERT INTO machines(owner,alias,host,port,username,last_used)
            VALUES(?,?,?,?,?,?) ON CONFLICT(owner,host,port,username) DO UPDATE SET
            alias=CASE WHEN excluded.alias='' THEN machines.alias ELSE excluded.alias END,
            last_used=excluded.last_used""",
            (_CURRENT_USER.get(), alias.strip(), host.strip(), port, username.strip(), time.time()))


@router.get("/auth/config")
def auth_config():
    return {"client_id": auth.client_id(), "configured": auth.is_configured()}


@router.post("/auth/google")
def google_sign_in(request: Request, payload: GoogleSignInRequest):
    if not auth.is_configured():
        raise HTTPException(503, "Google sign-in is not configured on this server")
    _require_https(request)
    try:
        user = auth.verify_google_credential(payload.credential)
    except auth.AuthError as exc:
        raise HTTPException(403, str(exc)) from exc
    db = _connect_audit_db()
    try:
        token = auth.create_session(db, user)
    finally:
        db.close()
    return {"token": token, "email": user["email"], "name": user["name"]}


@router.get("/auth/me", dependencies=[Depends(_require_token)])
def auth_me(request: Request):
    return {"email": request.state.email}


@router.post("/auth/logout", dependencies=[Depends(_require_token)])
def logout(authorization: str | None = Header(default=None)):
    db = _connect_audit_db()
    try:
        auth.delete_session(db, (authorization or "").partition(" ")[2])
    finally:
        db.close()
    for item in runtime.list():
        runtime.disconnect(item["id"])
    return {"status": "signed-out"}


@router.get("/machines", dependencies=[Depends(_require_token)])
def list_machines():
    with _connect_audit_db() as db:
        _machines_table(db)
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT id,alias,host,port,username,last_used FROM machines "
            "WHERE owner=? ORDER BY last_used DESC", (_CURRENT_USER.get(),)).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.post("/machines", dependencies=[Depends(_require_operator)])
def add_machine(payload: MachineRequest):
    _save_machine(payload.host, payload.port, payload.username, payload.alias)
    return {"ok": True}


@router.delete("/machines/{machine_id}", dependencies=[Depends(_require_operator)])
def delete_machine(machine_id: int):
    with _connect_audit_db() as db:
        _machines_table(db)
        deleted = db.execute("DELETE FROM machines WHERE id=? AND owner=?",
                             (machine_id, _CURRENT_USER.get())).rowcount
    if not deleted:
        raise HTTPException(404, "Saved host not found")
    return {"ok": True}


@router.get("/connections", dependencies=[Depends(_require_token)])
def connections():
    return runtime.list()


@router.post("/connections", dependencies=[Depends(_require_operator)])
def connect(payload: ConnectRequest):
    try:
        result = runtime.connect(**payload.model_dump(exclude_none=True))
        _audit(result["id"], "ssh", "connect", f'{result["username"]}@{result["host"]}:{result["port"]}', "succeeded")
        _save_machine(result["host"], result["port"], result["username"])
        return result
    except Exception as exc:
        raise HTTPException(400, str(exc)[:500]) from exc


@router.delete("/connections/{connection_id}", dependencies=[Depends(_require_operator)])
def disconnect(connection_id: str):
    _connection(connection_id)
    runtime.disconnect(connection_id)
    _audit(connection_id, "ssh", "disconnect", connection_id, "succeeded")
    return {"status": "disconnected"}


def _remote_os_family(connection_id: str) -> str:
    try:
        result = runtime.execute(connection_id, "uname -s", timeout=8)
        if result["exit_code"] == 0:
            value = result["stdout"].strip().lower()
            if "linux" in value:
                return "linux"
            if "darwin" in value:
                return "macos"
    except Exception:
        pass
    try:
        result = runtime.execute(
            connection_id,
            'powershell -NoProfile -Command "$PSVersionTable.PSVersion.ToString()"',
            timeout=8,
        )
        if result["exit_code"] == 0 and result["stdout"].strip():
            return "windows"
    except Exception:
        pass
    return "unknown"


@router.get("/system/identity", dependencies=[Depends(_require_token)])
def remote_system_identity(connection_id: str):
    family = _remote_os_family(connection_id)
    command = 'powershell -NoProfile -Command "hostname"' if family == "windows" else "hostname"
    hostname = _run(connection_id, command, timeout=8).strip().splitlines()[0]
    return {"hostname": hostname, "os": family, "target": "active SSH host"}


@router.get("/system/{kind}", dependencies=[Depends(_require_token)])
def remote_system_inspection(kind: str, connection_id: str):
    family = _remote_os_family(connection_id)
    commands = {
        "linux": {
            "processes": "ps -eo pid,ppid,user,%cpu,%mem,stat,comm --sort=-%cpu 2>&1 | head -51",
            "disk": "df -h 2>&1 | head -51",
            "ports": "ss -lntup 2>&1 | head -101",
            "services": "systemctl --no-pager --type=service --state=running 2>&1 | head -101",
            "metrics": "printf 'HOST='; hostname; printf '\\nUPTIME='; uptime; printf '\\nMEMORY='; free -h 2>&1; printf '\\nDISK='; df -h /",
            "network": "ip -brief address 2>&1; ip route 2>&1; ss -s 2>&1",
            "logs": "journalctl -n 200 --no-pager 2>&1 | head -201",
            "packages": "if command -v dpkg-query >/dev/null 2>&1; then dpkg-query -W 2>&1 | head -101; elif command -v rpm >/dev/null 2>&1; then rpm -qa 2>&1 | head -101; fi",
        },
        "macos": {
            "processes": "ps -Ao pid,ppid,user,%cpu,%mem,state,comm -r | head -51",
            "disk": "df -h",
            "ports": "lsof -nP -iTCP -sTCP:LISTEN 2>&1 | head -101",
            "services": "launchctl list 2>&1 | head -101",
            "metrics": "printf 'HOST='; hostname; printf '\\nUPTIME='; uptime; printf '\\nMEMORY='; vm_stat; printf '\\nDISK='; df -h /",
            "network": "ifconfig 2>&1; netstat -rn 2>&1",
            "logs": "log show --last 1h --style compact --info 2>&1 | head -201",
            "packages": "brew list --versions 2>&1 | head -101",
        },
        "windows": {
            "processes": 'powershell -NoProfile -Command "Get-Process | Sort-Object CPU -Descending | Select-Object -First 50 Id,ProcessName,CPU,WorkingSet64 | Format-Table -AutoSize"',
            "disk": 'powershell -NoProfile -Command "Get-Volume | Select-Object DriveLetter,FileSystemLabel,FileSystem,Size,SizeRemaining | Format-Table -AutoSize"',
            "ports": 'powershell -NoProfile -Command "Get-NetTCPConnection -State Listen | Select-Object -First 100 LocalAddress,LocalPort,OwningProcess | Format-Table -AutoSize"',
            "services": 'powershell -NoProfile -Command "Get-Service | Where-Object Status -eq Running | Select-Object -First 100 Name,DisplayName,Status | Format-Table -AutoSize"',
            "metrics": 'powershell -NoProfile -Command "hostname; Get-CimInstance Win32_OperatingSystem | Select-Object Caption,LastBootUpTime,TotalVisibleMemorySize,FreePhysicalMemory; Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free"',
            "network": 'powershell -NoProfile -Command "Get-NetIPConfiguration; Get-NetRoute | Select-Object -First 50"',
            "logs": 'powershell -NoProfile -Command "Get-WinEvent -LogName System -MaxEvents 100 | Select-Object TimeCreated,Id,LevelDisplayName,ProviderName,Message | Format-List"',
            "packages": 'powershell -NoProfile -Command "Get-Package | Select-Object -First 100 Name,Version,ProviderName | Format-Table -AutoSize"',
        },
    }
    command = commands.get(family, {}).get(kind)
    if not command:
        raise HTTPException(404 if family in commands else 501, "Unsupported system inspection or remote OS")
    try:
        result = runtime.execute(connection_id, command, timeout=20)
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc
    status = "succeeded" if result["exit_code"] == 0 else "failed"
    _audit(connection_id, "system", kind, "active SSH host", status, None if status == "succeeded" else result["exit_code"])
    if status == "failed" and not result["stdout"].strip():
        raise HTTPException(502, result["stderr"].strip()[:1000] or "System inspection failed")
    return {"target": "active SSH host", "os": family, "kind": kind,
            "output": result["stdout"][:50000],
            "warning": result["stderr"].strip()[:1000] if result["stderr"].strip() else None}


@router.post("/system/process/terminate", dependencies=[Depends(_require_operator)])
def remote_terminate_process(connection_id: str, payload: ProcessTerminateRequest):
    if payload.pid != payload.confirm_pid or payload.pid <= 1:
        raise HTTPException(409, "Confirm the exact process ID; PID 1 is protected")
    family = _remote_os_family(connection_id)
    command = (
        f"powershell -NoProfile -Command \"Stop-Process -Id {payload.pid} -Force\""
        if family == "windows" else f"kill -TERM {payload.pid}"
    )
    if family not in {"linux", "macos", "windows"}:
        raise HTTPException(501, "Process termination is unsupported for this remote OS")
    try:
        result = runtime.execute(connection_id, command, timeout=15)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "system", "terminate-process", f"pid/{payload.pid}", status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            raise HTTPException(502, result["stderr"].strip()[:1000] or "Process termination failed")
        return {"ok": True, "pid": payload.pid, "output": result["stdout"].strip()}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/system/service", dependencies=[Depends(_require_operator)])
def remote_service_action(connection_id: str, payload: ServiceActionRequest):
    name, action = payload.name.strip(), payload.action.strip().lower()
    if action not in {"start", "stop", "restart"} or not re.fullmatch(r"[A-Za-z0-9_.@:-]{1,128}", name):
        raise HTTPException(400, "Invalid service name or action")
    target = f"{action} service/{name}"
    if payload.confirm_target != target:
        raise HTTPException(409, "Confirm the exact service action and name")
    family = _remote_os_family(connection_id)
    if family == "linux":
        command = f"systemctl {action} {shlex.quote(name)}"
    elif family == "windows":
        verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
        command = f"powershell -NoProfile -Command \"{verb} -Name '{name}' -ErrorAction Stop\""
    elif family == "macos":
        safe_name = shlex.quote(name)
        command = f"launchctl stop {safe_name}; launchctl start {safe_name}" if action == "restart" else f"launchctl {action} {safe_name}"
    else:
        raise HTTPException(501, "Service actions are supported only on Linux, macOS and Windows")
    try:
        result = runtime.execute(connection_id, command, timeout=30)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "system", "service-" + action, name, status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            raise HTTPException(502, result["stderr"].strip()[:1000] or "Service action failed")
        return {"ok": True, "action": action, "service": name, "output": result["stdout"].strip()}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/system/power", dependencies=[Depends(_require_admin)])
def remote_power_action(connection_id: str, payload: PowerActionRequest):
    action = payload.action.strip().lower()
    if action not in {"reboot", "shutdown"}:
        raise HTTPException(400, "Action must be reboot or shutdown")
    family = _remote_os_family(connection_id)
    hostname_command = 'powershell -NoProfile -Command "hostname"' if family == "windows" else "hostname"
    hostname = _run(connection_id, hostname_command, timeout=8).strip().splitlines()[0]
    expected = f"{action.upper()} {hostname}"
    if payload.confirm_target != hostname or payload.confirm_phrase != expected:
        raise HTTPException(409, f"Confirm target hostname and type exactly: {expected}")
    if family == "windows":
        command = "shutdown /r /t 60 /c \"Requested through KubeDock Web\"" if action == "reboot" else "shutdown /s /t 60 /c \"Requested through KubeDock Web\""
    elif family in {"linux", "macos"}:
        command = "shutdown -r +1" if action == "reboot" else "shutdown -h +1"
    else:
        raise HTTPException(501, "Power management is unsupported for this remote OS")
    try:
        result = runtime.execute(connection_id, command, timeout=15)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "system", "power-" + action, hostname, status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            raise HTTPException(502, result["stderr"].strip()[:1000] or "Power action failed")
        return {"ok": True, "action": action, "hostname": hostname, "output": result["stdout"].strip(), "scheduled_delay_seconds": 60}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.get("/overview", dependencies=[Depends(_require_token)])
def overview(connection_id: str):
    _connection(connection_id)
    result: dict[str, Any] = {"host": None, "kubernetes": None, "docker": None}
    try:
        host = _run(connection_id, "hostname", timeout=10).strip()
        result["host"] = host
    except HTTPException as exc:
        result["host_error"] = str(exc.detail)[:300]
    try:
        pods = json.loads(_run(connection_id, "kubectl get pods -A -o json", timeout=45))
        nodes = json.loads(_run(connection_id, "kubectl get nodes -o json", timeout=45))
        deployments = json.loads(_run(connection_id, "kubectl get deployments -A -o json", timeout=45))
        items = pods.get("items", [])
        result["kubernetes"] = {
            "pods": len(items), "running_pods": sum(1 for item in items if (item.get("status") or {}).get("phase") == "Running"),
            "nodes": len(nodes.get("items", [])), "deployments": len(deployments.get("items", [])),
        }
    except (HTTPException, json.JSONDecodeError) as exc:
        result["kubernetes_error"] = (str(exc.detail) if isinstance(exc, HTTPException) else "kubectl returned invalid JSON")[:300]
    try:
        running = _run(connection_id, "docker ps -q", timeout=20).splitlines()
        total = _run(connection_id, "docker ps -aq", timeout=20).splitlines()
        result["docker"] = {"running_containers": len([x for x in running if x.strip()]),
                            "total_containers": len([x for x in total if x.strip()])}
    except HTTPException as exc:
        result["docker_error"] = str(exc.detail)[:300]
    return result


@router.get("/connections/{connection_id}/system", dependencies=[Depends(_require_token)])
def system_info(connection_id: str):
    _connection(connection_id)
    family = _remote_os_family(connection_id)
    if family == "windows":
        commands = {
            "hostname": "hostname",
            "platform": 'powershell -NoProfile -Command "(Get-CimInstance Win32_OperatingSystem).Caption"',
            "uptime": 'powershell -NoProfile -Command "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime"',
            "cpu": 'powershell -NoProfile -Command "(Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum"',
            "memory": 'powershell -NoProfile -Command "Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory | Format-List"',
            "disk": 'powershell -NoProfile -Command "Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free | Format-Table -AutoSize"',
        }
    elif family == "macos":
        commands = {"hostname": "hostname", "platform": "uname -sr", "uptime": "uptime",
                    "cpu": "sysctl -n hw.ncpu", "memory": "vm_stat", "disk": "df -P"}
    else:
        commands = {"hostname": "hostname", "platform": "uname -srmo", "uptime": "uptime",
                    "cpu": "nproc", "memory": "free -b", "disk": "df -P -B1"}
    result = {}
    for key, command in commands.items():
        try:
            result[key] = _run(connection_id, command, timeout=15).strip()
        except HTTPException as exc:
            result[key] = f"Unavailable: {exc.detail}"
    return result


@router.get("/kubernetes/contexts", dependencies=[Depends(_require_token)])
def kube_contexts(connection_id: str):
    output = _run(connection_id, "kubectl config get-contexts -o name", timeout=20)
    return {"contexts": [line.strip() for line in output.splitlines() if line.strip()]}


def _kube_prefix(connection_id: str, context: str | None) -> str:
    if not context:
        return ""
    contexts = _run(connection_id, "kubectl config get-contexts -o name", timeout=20).splitlines()
    if context not in [item.strip() for item in contexts]:
        raise HTTPException(400, "Unknown Kubernetes context")
    return "--context " + shlex.quote(context) + " "


@router.get("/kubernetes/contexts/{name}", dependencies=[Depends(_require_token)])
def inspect_kubernetes_context(name: str, connection_id: str):
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", name):
        raise HTTPException(400, "Invalid Kubernetes context name")
    output = _run(connection_id, f"kubectl config view --minify --context {shlex.quote(name)} -o json", timeout=20)
    try:
        config = json.loads(output)
        context = (config.get("contexts") or [{}])[0].get("context") or {}
        return {"name": name, "cluster": context.get("cluster"), "user": context.get("user"),
                "namespace": context.get("namespace", "default")}
    except (json.JSONDecodeError, IndexError, AttributeError) as exc:
        raise HTTPException(502, "Unable to parse Kubernetes context configuration") from exc


@router.post("/kubernetes/contexts/register", dependencies=[Depends(_require_admin)])
def register_kubernetes_context(connection_id: str, payload: KubernetesContextRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    for value in (payload.context_name, payload.cluster, payload.user):
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", value):
            raise HTTPException(400, "Invalid context, cluster or user identifier")
    namespace = _ensure_mutable_namespace(payload.namespace)
    existing_contexts = _run(connection_id, "kubectl config get-contexts -o name", timeout=15).splitlines()
    if payload.context_name in [item.strip() for item in existing_contexts]:
        raise HTTPException(409, "That context already exists; choose a new name")
    clusters = _run(connection_id, "kubectl config get-clusters", timeout=15).splitlines()
    users = _run(connection_id, "kubectl config get-users", timeout=15).splitlines()
    if payload.cluster not in clusters or payload.user not in users:
        raise HTTPException(404, "The selected cluster and user must already exist in the remote kubeconfig")
    command = (
        "kubectl config set-context " + shlex.quote(payload.context_name)
        + " --cluster " + shlex.quote(payload.cluster)
        + " --user " + shlex.quote(payload.user)
        + " --namespace " + shlex.quote(namespace)
    )
    try:
        output = _run(connection_id, command, timeout=20)
        _audit(connection_id, "kubernetes", "register-context", payload.context_name, "succeeded")
        return {"ok": True, "context": payload.context_name, "output": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "register-context", payload.context_name, "failed", exc.status_code)
        raise


@router.post("/kubernetes/contexts/delete", dependencies=[Depends(_require_admin)])
def delete_kubernetes_context(connection_id: str, payload: KubernetesContextDeleteRequest):
    if not payload.confirm or payload.confirm_target != payload.context_name:
        raise HTTPException(409, "Confirm the exact Kubernetes context name")
    name = payload.context_name
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", name):
        raise HTTPException(400, "Invalid Kubernetes context name")
    current = _run(connection_id, "kubectl config current-context", timeout=15).strip()
    if current == name:
        raise HTTPException(409, "Switch to another context before deleting the current context")
    try:
        output = _run(connection_id, f"kubectl config delete-context {shlex.quote(name)}", timeout=20)
        _audit(connection_id, "kubernetes", "delete-context", name, "succeeded")
        return {"ok": True, "context": name, "output": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "delete-context", name, "failed", exc.status_code)
        raise


@router.get("/kubernetes/{resource}", dependencies=[Depends(_require_token)])
def kubernetes_resources(connection_id: str, resource: str, namespace: str | None = None, context: str | None = None):
    allowed = {"pods", "deployments", "services", "nodes", "namespaces", "events", "ingresses", "statefulsets", "daemonsets"}
    if resource not in allowed:
        raise HTTPException(404, "Unsupported Kubernetes resource")
    args = ["get", resource, "-o", "json"]
    if resource not in {"nodes", "namespaces"}:
        args.extend(["-A"] if not namespace else ["-n", _resource_name(namespace)])
    output = _run(connection_id, "kubectl " + _kube_prefix(connection_id, context) + " ".join(shlex.quote(x) for x in args), timeout=45)
    try:
        payload = json.loads(output)
    except json.JSONDecodeError as exc:
        raise HTTPException(502, "kubectl returned invalid JSON") from exc
    return {"items": payload.get("items", []), "kind": payload.get("kind", resource)}


@router.post("/kubernetes/deployments/{name}/scale", dependencies=[Depends(_require_operator)])
def scale_deployment(name: str, connection_id: str, payload: ScaleRequest, context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    name = _resource_name(name)
    namespace = _ensure_mutable_namespace(payload.namespace)
    command = (
        f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} scale deployment "
        f"{shlex.quote(name)} --replicas={payload.replicas}"
    )
    try:
        output = _run(connection_id, command, timeout=60)
        _audit(connection_id, "kubernetes", "scale", f"{namespace}/{name} replicas={payload.replicas}", "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "scale", f"{namespace}/{name}", "failed", exc.status_code)
        raise


@router.post("/kubernetes/pods/{name}/delete", dependencies=[Depends(_require_operator)])
def delete_pod(name: str, connection_id: str, namespace: str = "default", payload: ConfirmRequest = ConfirmRequest(), context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    name, namespace = _resource_name(name), _ensure_mutable_namespace(namespace)
    try:
        output = _run(connection_id, f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} delete pod {shlex.quote(name)} --wait=false", timeout=60)
        _audit(connection_id, "kubernetes", "delete-pod", f"{namespace}/{name}", "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "delete-pod", f"{namespace}/{name}", "failed", exc.status_code)
        raise


@router.get("/docker/containers", dependencies=[Depends(_require_token)])
def docker_containers(connection_id: str, all: bool = True):
    flag = "-a" if all else ""
    output = _run(connection_id, f"docker ps {flag} --format '{{{{json .}}}}'", timeout=30)
    items = []
    for line in output.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"items": items}


@router.post("/docker/containers/create", dependencies=[Depends(_require_operator)])
def docker_create_container(connection_id: str, payload: DockerCreateRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    image = payload.image.strip()
    name = (payload.name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}", image):
        raise HTTPException(400, "Invalid Docker image reference")
    if payload.confirm_target != image:
        raise HTTPException(409, "Confirm the exact Docker image reference")
    if name and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
        raise HTTPException(400, "Invalid Docker container name")
    args = ["docker", "create"]
    if name:
        args += ["--name", name]
    for mapping in payload.ports:
        match = re.fullmatch(r"([0-9]{1,5}):([0-9]{1,5})", mapping)
        if not match or not all(1 <= int(part) <= 65535 for part in match.groups()):
            raise HTTPException(400, "Port mappings must use local:container numeric ports")
        args += ["-p", mapping]
    for key, value in payload.environment.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", key):
            raise HTTPException(400, "Invalid environment variable name")
        if len(value) > 4096 or "\x00" in value:
            raise HTTPException(400, "Environment values are limited to 4096 characters")
        args += ["-e", key + "=" + value]
    args.append(image)
    command = " ".join(shlex.quote(arg) for arg in args)
    try:
        result = runtime.execute(connection_id, command, timeout=60)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "docker", "create-container", name or image, status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            detail = "Docker container creation failed; environment values were suppressed." if payload.environment else result["stderr"].strip()[:1000]
            raise HTTPException(502, detail or "Docker container creation failed")
        return {"ok": True, "name": name or None, "image": image,
                "container_id": result["stdout"].strip().splitlines()[0] if result["stdout"].strip() else None}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/docker/resources/remove", dependencies=[Depends(_require_operator)])
def docker_remove_resource(connection_id: str, payload: DockerResourceRemoveRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    kind = payload.kind.strip().lower()
    identifier = payload.identifier.strip()
    if kind not in {"images", "volumes", "networks"}:
        raise HTTPException(400, "Only image, volume and network removal is supported")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,255}", identifier):
        raise HTTPException(400, "Invalid Docker resource identifier")
    target = f"{kind}/{identifier}"
    if payload.confirm_target != target:
        raise HTTPException(409, "Confirm the exact Docker resource target")
    subcommand = {"images": "image rm", "volumes": "volume rm", "networks": "network rm"}[kind]
    try:
        output = _run(connection_id, f"docker {subcommand} {shlex.quote(identifier)}", timeout=60)
        _audit(connection_id, "docker", "remove-" + kind, target, "succeeded")
        return {"ok": True, "target": target, "output": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "docker", "remove-" + kind, target, "failed", exc.status_code)
        raise


@router.get("/docker/compose", dependencies=[Depends(_require_token)])
def docker_compose_projects(connection_id: str):
    output = _run(connection_id, "docker compose ls --format json", timeout=30)
    try:
        projects = json.loads(output or "[]")
        if not isinstance(projects, list):
            raise ValueError("Expected a JSON array")
        return {"items": projects}
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(502, "Docker Compose returned invalid project data") from exc


@router.post("/docker/compose/action", dependencies=[Depends(_require_operator)])
def docker_compose_action(connection_id: str, payload: DockerComposeActionRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    project = payload.project.strip()
    action = payload.action.strip().lower()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", project):
        raise HTTPException(400, "Invalid Compose project name")
    if action not in {"start", "stop", "restart", "up", "down"}:
        raise HTTPException(400, "Unsupported Compose action")
    if payload.confirm_target != project:
        raise HTTPException(409, "Confirm the exact Compose project name")
    projects = json.loads(_run(connection_id, "docker compose ls --format json", timeout=30) or "[]")
    match = next((item for item in projects if str(item.get("Name") or item.get("Project") or "") == project), None)
    if not match:
        raise HTTPException(404, "Compose project was not found")
    config_files = match.get("ConfigFiles") or match.get("ConfigFile")
    if isinstance(config_files, str):
        config_files = [part.strip() for part in config_files.split(",") if part.strip()]
    if not isinstance(config_files, list) or not config_files:
        raise HTTPException(409, "Compose project has no discoverable configuration file")
    args = ["docker", "compose", "-p", project]
    for path in config_files:
        if not isinstance(path, str) or not path.startswith("/") or "\x00" in path:
            raise HTTPException(400, "Compose configuration path is invalid")
        args += ["-f", path]
    args += ["up", "-d"] if action == "up" else ["down"] if action == "down" else [action]
    try:
        result = runtime.execute(connection_id, " ".join(shlex.quote(arg) for arg in args), timeout=120)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "docker", "compose-" + action, project, status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            raise HTTPException(502, result["stderr"].strip()[:1000] or "Compose action failed")
        return {"ok": True, "project": project, "action": action, "output": result["stdout"].strip()}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.get("/docker/stats", dependencies=[Depends(_require_token)])
def docker_stats(connection_id: str):
    output = _run(connection_id, "docker stats --no-stream --format '{{json .}}'", timeout=45)
    items = []
    for line in output.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"items": items}


@router.post("/docker/containers/{container_id}/exec", dependencies=[Depends(_require_operator)])
def docker_exec(container_id: str, connection_id: str, payload: DockerExecRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    if not _ID_RE.fullmatch(container_id or ""):
        raise HTTPException(400, "Invalid container identifier")
    command = f"docker exec {shlex.quote(container_id)} sh -lc {shlex.quote(payload.command)}"
    try:
        result = runtime.execute(connection_id, command, timeout=120)
        _audit(connection_id, "docker", "exec", container_id, "succeeded" if result["exit_code"] == 0 else "failed", None if result["exit_code"] == 0 else result["exit_code"])
        return result
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/docker/build", dependencies=[Depends(_require_operator)])
def docker_build(connection_id: str, payload: DockerBuildRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    image = payload.image.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}", image):
        raise HTTPException(400, "Invalid Docker image reference")
    connection, sftp = _sftp(connection_id)
    try:
        context = _safe_sftp_path(sftp, payload.context_path, _remote_root(connection_id, sftp))
        info = sftp.stat(context)
        if not stat.S_ISDIR(info.st_mode):
            raise HTTPException(400, "Docker build context must be a remote directory")
    finally:
        sftp.close()
    command = f"docker build -t {shlex.quote(image)} {shlex.quote(context)}"
    try:
        result = runtime.execute(connection_id, command, timeout=120)
        _audit(connection_id, "docker", "build", image + " from " + context, "succeeded" if result["exit_code"] == 0 else "failed", None if result["exit_code"] == 0 else result["exit_code"])
        return result
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.get("/docker/images", dependencies=[Depends(_require_token)])
def docker_images(connection_id: str):
    output = _run(connection_id, "docker images --format '{{json .}}'", timeout=30)
    items = []
    for line in output.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"items": items}


@router.post("/docker/containers/{container_id}/actions/{action}", dependencies=[Depends(_require_operator)])
def docker_action(container_id: str, action: str, connection_id: str, payload: ConfirmRequest):
    if action not in {"start", "stop", "restart", "remove"}:
        raise HTTPException(404, "Unsupported Docker action")
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    if not _ID_RE.fullmatch(container_id or ""):
        raise HTTPException(400, "Invalid container identifier")
    subcommand = "rm -f" if action == "remove" else action
    try:
        output = _run(connection_id, f"docker {subcommand} {shlex.quote(container_id)}", timeout=90)
        _audit(connection_id, "docker", action, container_id, "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "docker", action, container_id, "failed", exc.status_code)
        raise


@router.get("/files", dependencies=[Depends(_require_token)])
def list_files(connection_id: str, path: str = ""):
    _connection(connection_id)
    try:
        connection, sftp = runtime.sftp(connection_id)
        try:
            root = _remote_root(connection_id, sftp)
            target = _safe_sftp_path(sftp, path, root)
            entries = []
            for item in sftp.listdir_attr(target):
                entries.append({
                    "name": item.filename, "path": posix_path(target, item.filename),
                    "is_dir": bool(item.st_mode & 0o040000),
                    "size": int(item.st_size), "modified": int(item.st_mtime),
                })
            return {"root": root, "path": target, "items": sorted(entries, key=lambda x: (not x["is_dir"], x["name"].lower()))}
        finally:
            sftp.close()
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, str(exc)) from exc


def posix_path(parent: str, child: str) -> str:
    import posixpath
    return posixpath.join(parent, child)


@router.get("/files/read", dependencies=[Depends(_require_token)])
def read_file(connection_id: str, path: str):
    _connection(connection_id)
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, path, _remote_root(connection_id, sftp))
        info = sftp.stat(target)
        if info.st_size > 2_000_000:
            raise HTTPException(413, "File is larger than the 2 MB editor limit")
        with sftp.open(target, "rb") as handle:
            data = handle.read(2_000_001)
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(415, "Only UTF-8 text files can be edited in the browser") from exc
        return {"path": target, "content": content, "size": len(data)}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/files/write", dependencies=[Depends(_require_operator)])
def write_file(connection_id: str, payload: FileWriteRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required before overwriting a remote file")
    _connection(connection_id)
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, payload.path, _remote_root(connection_id, sftp), allow_missing=True)
        data = payload.content.encode("utf-8")
        if len(data) > 2_000_000:
            raise HTTPException(413, "Text editor saves are limited to 2 MB")
        with sftp.open(target, "wb") as handle:
            handle.write(data)
        _audit(connection_id, "files", "write", target, "succeeded")
        return {"path": target, "written_bytes": len(payload.content.encode("utf-8"))}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        _audit(connection_id, "files", "write", payload.path, "failed", 500)
        raise HTTPException(400, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/files/upload", dependencies=[Depends(_require_operator)])
def upload_file(connection_id: str, payload: FileUploadRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required before uploading a remote file")
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except Exception as exc:
        raise HTTPException(400, "Invalid base64 file payload") from exc
    if len(data) > 8_000_000:
        raise HTTPException(413, "Uploads are limited to 8 MB")
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, payload.path, _remote_root(connection_id, sftp), allow_missing=True)
        with sftp.open(target, "wb") as handle:
            handle.write(data)
        _audit(connection_id, "files", "upload", target, "succeeded")
        return {"path": target, "written_bytes": len(data)}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        _audit(connection_id, "files", "upload", payload.path, "failed", 500)
        raise HTTPException(400, str(exc)) from exc
    finally:
        sftp.close()


@router.get("/files/download", dependencies=[Depends(_require_token)])
def download_file(connection_id: str, path: str):
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, path, _remote_root(connection_id, sftp))
        info = sftp.stat(target)
        if info.st_size > 8_000_000:
            raise HTTPException(413, "Downloads are limited to 8 MB")
        with sftp.open(target, "rb") as handle:
            data = handle.read(8_000_001)
        if len(data) > 8_000_000:
            raise HTTPException(413, "Downloads are limited to 8 MB")
        return {"path": target, "content_base64": base64.b64encode(data).decode("ascii"), "size": len(data)}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, str(exc)) from exc
    finally:
        sftp.close()


@router.get("/files/search", dependencies=[Depends(_require_token)])
def search_files(connection_id: str, q: str, path: str = "", limit: int = 100):
    if not q or len(q) > 128:
        raise HTTPException(400, "Search text must contain 1 to 128 characters")
    limit = max(1, min(int(limit), 200))
    connection, sftp = runtime.sftp(connection_id)
    try:
        root = _remote_root(connection_id, sftp)
        start = _safe_sftp_path(sftp, path, root)
        pending = [start]
        matches = []
        visited = 0
        while pending and visited < 5000 and len(matches) < limit:
            current = pending.pop()
            for item in sftp.listdir_attr(current):
                visited += 1
                full_path = posixpath.join(current, item.filename)
                if q.casefold() in item.filename.casefold():
                    matches.append({
                        "name": item.filename, "path": full_path,
                        "is_dir": bool(item.st_mode & 0o040000),
                        "size": int(item.st_size),
                    })
                # Do not follow symbolic links during recursive traversal.
                if item.st_mode & 0o040000 and not item.st_mode & 0o120000:
                    pending.append(full_path)
                if visited >= 5000 or len(matches) >= limit:
                    break
        return {"items": matches, "visited": visited, "truncated": bool(pending)}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/files/mkdir", dependencies=[Depends(_require_operator)])
def make_directory(connection_id: str, payload: FilePathRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required before creating a remote directory")
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, payload.path, _remote_root(connection_id, sftp), allow_missing=True)
        sftp.mkdir(target)
        _audit(connection_id, "files", "mkdir", target, "succeeded")
        return {"path": target}
    except (UnsafeOperation, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/files/delete", dependencies=[Depends(_require_operator)])
def delete_file(connection_id: str, payload: FilePathRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    connection, sftp = runtime.sftp(connection_id)
    try:
        target = _safe_sftp_path(sftp, payload.path, _remote_root(connection_id, sftp))
        info = sftp.stat(target)
        if info.st_mode & 0o040000:
            raise HTTPException(400, "Directory deletion is disabled in the web file manager")
        sftp.remove(target)
        _audit(connection_id, "files", "delete", target, "succeeded")
        return {"deleted": target}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(404, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/files/rename", dependencies=[Depends(_require_operator)])
def rename_file(connection_id: str, payload: RenameRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    connection, sftp = runtime.sftp(connection_id)
    try:
        root = _remote_root(connection_id, sftp)
        source = _safe_sftp_path(sftp, payload.source, root)
        destination = _safe_sftp_path(sftp, payload.destination, root, allow_missing=True)
        sftp.rename(source, destination)
        _audit(connection_id, "files", "rename", f"{source} -> {destination}", "succeeded")
        return {"source": source, "destination": destination}
    except UnsafeOperation as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        sftp.close()


@router.post("/terminal/execute", dependencies=[Depends(_require_admin)])
def terminal_execute(connection_id: str, payload: TerminalExecuteRequest):
    if os.environ.get("KUBEDOCK_WEB_ALLOW_SHELL", "").lower() not in {"1", "true", "yes"}:
        raise HTTPException(403, "Remote shell is disabled. Set KUBEDOCK_WEB_ALLOW_SHELL=1 to enable it.")
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required before running a shell command")
    try:
        result = runtime.execute(connection_id, payload.command, timeout=60)
        _audit(connection_id, "terminal", "execute", "interactive shell command", "succeeded" if result["exit_code"] == 0 else "failed", None if result["exit_code"] == 0 else result["exit_code"])
        return result
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc


@router.websocket("/terminal/ws")
async def terminal_websocket(websocket: WebSocket):
    """Interactive SSH shell. Token is sent as the first WebSocket message, never in the URL."""
    await websocket.accept()
    channel = None
    connection_id = websocket.query_params.get("connection_id", "")
    opened = False
    try:
        client_host = websocket.client.host if websocket.client else ""
        try:
            peer = ipaddress.ip_address(client_host)
        except ValueError:
            peer = None
        if websocket.url.scheme != "wss" and not (peer and peer.is_loopback):
            await websocket.close(code=1008, reason="HTTPS/WSS is required for remote terminal access")
            return
        if os.environ.get("KUBEDOCK_WEB_ALLOW_SHELL", "").lower() not in {"1", "true", "yes"}:
            await websocket.close(code=1008, reason="Remote shell is disabled")
            return
        hello = await asyncio.wait_for(websocket.receive_json(), timeout=5)
        user = auth.find_session(_AUDIT_DB, str(hello.get("token", "")) if isinstance(hello, dict) else "")
        if user is None:
            await websocket.close(code=1008, reason="Sign in required")
            return
        _CURRENT_USER.set(user["sub"])
        _CURRENT_ROLE.set("admin")
        connection = runtime.get(connection_id)
        channel = connection.client.invoke_shell(term="xterm", width=120, height=36)
        channel.settimeout(1.0)
        opened = True
        _audit(connection_id, "terminal", "interactive-open", "interactive SSH shell", "succeeded")
        await websocket.send_json({"type": "ready", "message": "Interactive SSH session established"})

        async def receive_input():
            while True:
                message = await websocket.receive_json()
                if not isinstance(message, dict):
                    continue
                kind = message.get("type")
                if kind == "input":
                    data = str(message.get("data", ""))
                    if len(data) > 8192:
                        continue
                    await asyncio.to_thread(channel.sendall, data.encode("utf-8"))
                elif kind == "resize":
                    width = max(40, min(int(message.get("width", 120)), 300))
                    height = max(10, min(int(message.get("height", 36)), 120))
                    channel.resize_pty(width=width, height=height)
                elif kind == "close":
                    return

        async def send_output():
            while not channel.closed:
                if channel.recv_ready():
                    output = channel.recv(32768)
                    if output:
                        await websocket.send_json({"type": "output", "data": output.decode("utf-8", errors="replace")})
                elif channel.exit_status_ready():
                    await websocket.send_json({"type": "exit", "code": channel.recv_exit_status()})
                    return
                else:
                    await asyncio.sleep(0.02)

        reader = asyncio.create_task(receive_input())
        writer = asyncio.create_task(send_output())
        done, pending = await asyncio.wait({reader, writer}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            exception = task.exception()
            if exception and not isinstance(exception, WebSocketDisconnect):
                raise exception
    except asyncio.TimeoutError:
        await websocket.close(code=1008, reason="Authentication timed out")
    except WebSocketDisconnect:
        pass
    except NotConnected:
        await websocket.close(code=1008, reason="SSH connection is not active")
    except Exception:
        try:
            await websocket.close(code=1011, reason="Interactive terminal failed")
        except Exception:
            pass
    finally:
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass
        if opened:
            try:
                _audit(connection_id, "terminal", "interactive-close", "interactive SSH shell", "closed")
            except Exception:
                pass


@router.get("/operations", dependencies=[Depends(_require_token)])
def operations(limit: int = 100):
    bounded = max(1, min(int(limit), 500))
    if not _AUDIT_DB.exists():
        return {"items": []}
    with _connect_audit_db() as db:
        db.row_factory = sqlite3.Row
        columns = {row[1] for row in db.execute("PRAGMA table_info(operations)")}
        if "username" not in columns:
            db.execute("ALTER TABLE operations ADD COLUMN username TEXT NOT NULL DEFAULT 'single-admin'")
        rows = db.execute(
            "SELECT id,timestamp,connection_id,username,category,action,target,status,error_code "
            "FROM operations WHERE username=? ORDER BY id DESC LIMIT ?", (_CURRENT_USER.get(), bounded)
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/kubernetes/pods/{name}/logs", dependencies=[Depends(_require_token)])
def pod_logs(name: str, connection_id: str, namespace: str = "default", tail: int = 200, context: str | None = None):
    name, namespace = _resource_name(name), _resource_name(namespace)
    tail = max(1, min(int(tail), 2000))
    output = _run(
        connection_id,
        f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} logs {shlex.quote(name)} --all-containers=true --tail={tail}",
        timeout=45,
    )
    return {"name": name, "namespace": namespace, "logs": output}


@router.post("/docker/images/pull", dependencies=[Depends(_require_operator)])
def docker_pull_image(connection_id: str, payload: DockerImageRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    image = payload.image.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}", image):
        raise HTTPException(400, "Invalid Docker image reference")
    try:
        output = _run(connection_id, f"docker pull {shlex.quote(image)}", timeout=120)
        _audit(connection_id, "docker", "pull-image", image, "succeeded")
        return {"result": output[-12000:]}
    except HTTPException as exc:
        _audit(connection_id, "docker", "pull-image", image, "failed", exc.status_code)
        raise


@router.post("/docker/images/remove", dependencies=[Depends(_require_operator)])
def docker_remove_image(connection_id: str, payload: DockerImageRequest):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    image = payload.image.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}", image):
        raise HTTPException(400, "Invalid Docker image reference")
    try:
        output = _run(connection_id, f"docker image rm {shlex.quote(image)}", timeout=60)
        _audit(connection_id, "docker", "remove-image", image, "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "docker", "remove-image", image, "failed", exc.status_code)
        raise


@router.delete("/kubernetes/resources/{resource}/{name}", dependencies=[Depends(_require_operator)])
def delete_kubernetes_resource(resource: str, name: str, connection_id: str,
                               payload: KubernetesResourceDeleteRequest, context: str | None = None):
    allowed = {
        "pods", "deployments", "services", "configmaps", "secrets", "jobs", "cronjobs",
        "ingresses", "statefulsets", "daemonsets", "persistentvolumeclaims",
        "networkpolicies", "horizontalpodautoscalers", "poddisruptionbudgets",
        "replicasets", "serviceaccounts", "roles", "rolebindings",
    }
    resource = resource.strip().lower()
    if resource not in allowed:
        raise HTTPException(400, "Resource type is not supported for deletion")
    name, namespace = _resource_name(name), _ensure_mutable_namespace(payload.namespace)
    target = f"{namespace}/{resource}/{name}"
    if not payload.confirm or payload.confirm_target != target:
        raise HTTPException(409, "Confirm the exact Kubernetes resource target")
    command = (
        f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} "
        f"delete {shlex.quote(resource)} {shlex.quote(name)} --wait=false"
    )
    try:
        output = _run(connection_id, command, timeout=60)
        _audit(connection_id, "kubernetes", "delete-resource", target, "succeeded")
        return {"ok": True, "target": target, "output": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "delete-resource", target, "failed", exc.status_code)
        raise


@router.post("/kubernetes/deployments/{name}/restart", dependencies=[Depends(_require_operator)])
def restart_deployment(name: str, connection_id: str, payload: ConfirmRequest,
                       namespace: str = "default", context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    name, namespace = _resource_name(name), _ensure_mutable_namespace(namespace)
    try:
        output = _run(
            connection_id,
            f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} rollout restart deployment {shlex.quote(name)}",
            timeout=60,
        )
        _audit(connection_id, "kubernetes", "restart-deployment", f"{namespace}/{name}", "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "restart-deployment", f"{namespace}/{name}", "failed", exc.status_code)
        raise


@router.post("/kubernetes/deployments/{name}/delete", dependencies=[Depends(_require_operator)])
def delete_deployment(name: str, connection_id: str, payload: ConfirmRequest,
                      namespace: str = "default", context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    name, namespace = _resource_name(name), _ensure_mutable_namespace(namespace)
    try:
        output = _run(
            connection_id,
            f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} delete deployment {shlex.quote(name)} --wait=false",
            timeout=60,
        )
        _audit(connection_id, "kubernetes", "delete-deployment", f"{namespace}/{name}", "succeeded")
        return {"result": output.strip()}
    except HTTPException as exc:
        _audit(connection_id, "kubernetes", "delete-deployment", f"{namespace}/{name}", "failed", exc.status_code)
        raise


@router.post("/kubernetes/apply", dependencies=[Depends(_require_operator)])
def kubernetes_apply(connection_id: str, payload: KubernetesApplyRequest, context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    manifest = payload.manifest
    kind = str(manifest.get("kind", ""))
    api_version = str(manifest.get("apiVersion", ""))
    metadata = manifest.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise HTTPException(400, "Kubernetes manifest metadata must be an object")
    name = str(metadata.get("name", ""))
    namespace = str(metadata.get("namespace", "default"))
    allowed_kinds = {
        "Pod", "Deployment", "StatefulSet", "DaemonSet", "Service", "Ingress",
        "ConfigMap", "Secret", "Job", "CronJob", "ServiceAccount", "Role",
        "RoleBinding", "PersistentVolumeClaim", "NetworkPolicy",
        "HorizontalPodAutoscaler", "PodDisruptionBudget",
    }
    if not api_version or kind not in allowed_kinds or not _NAME_RE.fullmatch(name):
        raise HTTPException(400, "Only supported namespaced Kubernetes manifests with valid metadata are accepted")
    namespace = _ensure_mutable_namespace(namespace)
    manifest["metadata"]["namespace"] = namespace
    encoded = json.dumps(manifest).encode("utf-8")
    if len(encoded) > 1_000_000:
        raise HTTPException(413, "Kubernetes manifest is limited to 1 MB")
    prefix = "kubectl " + _kube_prefix(connection_id, context)
    target = f"{namespace}/{kind}/{name}"
    try:
        dry_run = runtime.execute(
            connection_id, prefix + "apply --dry-run=server -f -",
            timeout=120, input_data=encoded,
        )
        if dry_run["exit_code"] != 0:
            _audit(connection_id, "kubernetes", "apply-dry-run", target, "failed", dry_run["exit_code"])
            raise HTTPException(422, (dry_run["stderr"] or dry_run["stdout"]).strip()[:3000] or "Kubernetes server-side validation failed")
        result = runtime.execute(connection_id, prefix + "apply -f -", timeout=120, input_data=encoded)
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "kubernetes", "apply", target, status, None if status == "succeeded" else result["exit_code"])
        if result["exit_code"] != 0:
            raise HTTPException(502, (result["stderr"] or result["stdout"]).strip()[:3000] or "kubectl apply failed")
        return {"result": result["stdout"].strip(), "kind": kind, "name": name, "namespace": namespace}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/kubernetes/apply-yaml", dependencies=[Depends(_require_operator)])
def kubernetes_apply_yaml(connection_id: str, payload: KubernetesApplyYamlRequest, context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    try:
        documents = list(yaml.safe_load_all(payload.manifest_yaml))
    except yaml.YAMLError as exc:
        raise HTTPException(400, "Invalid Kubernetes YAML manifest") from exc
    if len(payload.manifest_yaml.encode("utf-8")) > 1_000_000:
        raise HTTPException(413, "Kubernetes manifest is limited to 1 MB")
    if not documents or len(documents) > 50:
        raise HTTPException(400, "A manifest must contain between 1 and 50 resources")
    allowed_kinds = {
        "Pod", "Deployment", "StatefulSet", "DaemonSet", "Service", "Ingress",
        "ConfigMap", "Secret", "Job", "CronJob", "ServiceAccount", "Role",
        "RoleBinding", "PersistentVolumeClaim", "NetworkPolicy",
        "HorizontalPodAutoscaler", "PodDisruptionBudget",
    }
    targets = []
    for document in documents:
        if not isinstance(document, dict):
            raise HTTPException(400, "Each YAML document must be a Kubernetes object")
        kind = str(document.get("kind", ""))
        api_version = str(document.get("apiVersion", ""))
        metadata = document.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise HTTPException(400, "Kubernetes manifest metadata must be an object")
        name = str(metadata.get("name", ""))
        namespace = _ensure_mutable_namespace(str(metadata.get("namespace", "default")))
        if not api_version or kind not in allowed_kinds or not _NAME_RE.fullmatch(name):
            raise HTTPException(400, "Only supported namespaced Kubernetes resources with valid names are accepted")
        metadata["namespace"] = namespace
        document["metadata"] = metadata
        targets.append(f"{namespace}/{kind}/{name}")
    command = "kubectl " + _kube_prefix(connection_id, context) + "apply --dry-run=server -f -"
    encoded = yaml.safe_dump_all(documents, sort_keys=False).encode("utf-8")
    try:
        dry_run = runtime.execute(connection_id, command, timeout=120, input_data=encoded)
        if dry_run["exit_code"] != 0:
            _audit(connection_id, "kubernetes", "apply-yaml-dry-run", ",".join(targets), "failed", dry_run["exit_code"])
            raise HTTPException(422, (dry_run["stderr"] or dry_run["stdout"]).strip()[:3000] or "Kubernetes server-side validation failed")
        result = runtime.execute(
            connection_id,
            "kubectl " + _kube_prefix(connection_id, context) + "apply -f -",
            timeout=120,
            input_data=encoded,
        )
        status = "succeeded" if result["exit_code"] == 0 else "failed"
        _audit(connection_id, "kubernetes", "apply-yaml", ",".join(targets), status, None if status == "succeeded" else result["exit_code"])
        if status == "failed":
            raise HTTPException(502, (result["stderr"] or result["stdout"]).strip()[:3000] or "kubectl apply failed")
        return {"ok": True, "resources": targets, "output": result["stdout"].strip()}
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.post("/kubernetes/pods/{name}/exec", dependencies=[Depends(_require_operator)])
def kubernetes_exec(name: str, connection_id: str, payload: KubernetesExecRequest,
                    context: str | None = None):
    if not payload.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    name, namespace = _resource_name(name), _ensure_mutable_namespace(payload.namespace)
    command = (
        f"kubectl {_kube_prefix(connection_id, context)}-n {shlex.quote(namespace)} "
        f"exec {shlex.quote(name)} -- sh -lc {shlex.quote(payload.command)}"
    )
    try:
        result = runtime.execute(connection_id, command, timeout=120)
        _audit(connection_id, "kubernetes", "exec", f"{namespace}/{name}", "succeeded" if result["exit_code"] == 0 else "failed", None if result["exit_code"] == 0 else result["exit_code"])
        return result
    except NotConnected as exc:
        raise HTTPException(404, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.get("/docker/containers/{container_id}/inspect", dependencies=[Depends(_require_token)])
def docker_inspect(container_id: str, connection_id: str):
    if not _ID_RE.fullmatch(container_id or ""):
        raise HTTPException(400, "Invalid container identifier")
    output = _run(connection_id, f"docker inspect {shlex.quote(container_id)}", timeout=30)
    try:
        return {"item": json.loads(output)[0]}
    except (json.JSONDecodeError, IndexError, TypeError) as exc:
        raise HTTPException(502, "Docker returned invalid inspect data") from exc


@router.get("/docker/containers/{container_id}/logs", dependencies=[Depends(_require_token)])
def docker_logs(container_id: str, connection_id: str, tail: int = 200):
    if not _ID_RE.fullmatch(container_id or ""):
        raise HTTPException(400, "Invalid container identifier")
    tail = max(1, min(int(tail), 2000))
    output = _run(connection_id, f"docker logs --tail={tail} {shlex.quote(container_id)} 2>&1", timeout=30)
    return {"logs": output}


@router.get("/docker/volumes", dependencies=[Depends(_require_token)])
def docker_volumes(connection_id: str):
    output = _run(connection_id, "docker volume ls --format '{{json .}}'", timeout=30)
    items = []
    for line in output.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"items": items}


@router.get("/docker/networks", dependencies=[Depends(_require_token)])
def docker_networks(connection_id: str):
    output = _run(connection_id, "docker network ls --format '{{json .}}'", timeout=30)
    items = []
    for line in output.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"items": items}


def _collect_ops_evidence(connection_id: str) -> dict[str, Any]:
    _connection(connection_id)
    evidence = {}
    checks = {
        "host": "hostname && uname -srmo && uptime",
        "cpu": "nproc && (cat /proc/loadavg 2>/dev/null || true)",
        "memory": "free -h",
        "disk": "df -h",
        "kubernetes_nodes": "kubectl get nodes -o wide",
        "kubernetes_events": "kubectl get events -A --sort-by=.lastTimestamp",
        "docker": "docker ps -a",
    }
    for key, command in checks.items():
        try:
            evidence[key] = {"status": "collected", "output": _run(connection_id, command, timeout=35)[:12000]}
        except HTTPException as exc:
            evidence[key] = {"status": "unavailable", "reason": str(exc.detail)[:500]}
    return evidence


@router.get("/ops-mind/snapshot", dependencies=[Depends(_require_token)])
def ops_mind_snapshot(connection_id: str):
    """Collect read-only evidence without claiming an AI diagnosis."""
    return {"collected_at": time.time(), "mode": "read-only evidence collection",
            "evidence": _collect_ops_evidence(connection_id)}


@router.post("/ops-mind/analyze", dependencies=[Depends(_require_operator)])
def ops_mind_analyze(connection_id: str, payload: AIQuestionRequest):
    """Ask a configured OpenAI-compatible provider to analyze collected evidence."""
    api_key = os.environ.get("KUBEDOCK_AI_API_KEY", "").strip()
    model = os.environ.get("KUBEDOCK_AI_MODEL", "").strip()
    endpoint = os.environ.get("KUBEDOCK_AI_BASE_URL", "https://api.openai.com/v1/chat/completions").strip()
    if not api_key or not model:
        raise HTTPException(503, "Configure KUBEDOCK_AI_API_KEY and KUBEDOCK_AI_MODEL on the web server")
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise HTTPException(400, "AI endpoint must use HTTPS unless it is a loopback local model")
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(400, "KUBEDOCK_AI_BASE_URL must be an absolute URL")
    if not endpoint.rstrip("/").endswith("/chat/completions"):
        endpoint = endpoint.rstrip("/") + "/chat/completions"
    evidence = _collect_ops_evidence(connection_id)
    system_prompt = (
        "You are KubeDock Ops Mind. Analyze only the supplied infrastructure evidence. "
        "Separate observed facts from hypotheses, call out missing evidence, and prioritize "
        "safe diagnostic next steps. Never claim to have executed commands or changed systems. "
        "Do not request credentials or secrets. Do not recommend destructive remediation without "
        "a human approval step."
    )
    body = json.dumps({
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Question: " + payload.question + "\\nEvidence JSON:\\n" + json.dumps(evidence)},
        ],
    }).encode("utf-8")
    request = urllib.request.Request(
        endpoint, data=body,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read(1_000_000).decode("utf-8"))
        answer = result["choices"][0]["message"]["content"]
        if not isinstance(answer, str):
            raise ValueError("Provider returned an invalid response")
        return {"model": model, "answer": answer[:20000], "evidence": evidence,
                "generated_at": time.time(), "mode": "AI analysis of read-only evidence"}
    except urllib.error.HTTPError as exc:
        raise HTTPException(502, "AI provider request failed with HTTP " + str(exc.code)) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HTTPException(502, "Unable to reach the configured AI provider") from exc
    except (KeyError, IndexError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(502, "AI provider returned an invalid response") from exc


@router.get("/preferences", dependencies=[Depends(_require_token)])
def get_preferences():
    username = _CURRENT_USER.get()[:128]
    with _connect_audit_db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS preferences (
            username TEXT PRIMARY KEY, theme TEXT NOT NULL DEFAULT 'midnight',
            kube_context TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL)""")
        row = db.execute(
            "SELECT theme,kube_context,updated_at FROM preferences WHERE username=?",
            (username,),
        ).fetchone()
    if not row:
        return {"theme": "midnight", "kube_context": "", "updated_at": None}
    return {"theme": row[0], "kube_context": row[1], "updated_at": row[2]}


@router.put("/preferences", dependencies=[Depends(_require_token)])
def save_preferences(payload: PreferencesRequest):
    context = payload.kube_context.strip()
    if context and not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", context):
        raise HTTPException(400, "Invalid Kubernetes context preference")
    username = _CURRENT_USER.get()[:128]
    updated_at = time.time()
    with _connect_audit_db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS preferences (
            username TEXT PRIMARY KEY, theme TEXT NOT NULL DEFAULT 'midnight',
            kube_context TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL)""")
        db.execute("""INSERT INTO preferences(username,theme,kube_context,updated_at)
            VALUES(?,?,?,?) ON CONFLICT(username) DO UPDATE SET
            theme=excluded.theme,kube_context=excluded.kube_context,updated_at=excluded.updated_at""",
            (username, payload.theme, context, updated_at))
    return {"ok": True, "theme": payload.theme, "kube_context": context, "updated_at": updated_at}


@router.get("/settings", dependencies=[Depends(_require_token)])
def settings():
    return {
        "remote_shell_enabled": os.environ.get("KUBEDOCK_WEB_ALLOW_SHELL", "").lower() in {"1", "true", "yes"},
        "file_root": _FILE_ROOT or "remote user's home directory",
        "ssh_host_key_policy": "strict system known_hosts verification",
        "remote_transport": "HTTPS required for non-loopback clients",
        "ai_provider": (os.environ.get("KUBEDOCK_AI_MODEL", "not configured") if os.environ.get("KUBEDOCK_AI_API_KEY") else "not configured"),
        "access_role": _CURRENT_ROLE.get(),
        "can_operate": _CURRENT_ROLE.get() in {"admin", "operator"},
        "can_use_shell": _CURRENT_ROLE.get() == "admin" and os.environ.get("KUBEDOCK_WEB_ALLOW_SHELL", "").lower() in {"1", "true", "yes"},
    }


@router.on_event("shutdown")
def shutdown_runtime():
    runtime.close()
