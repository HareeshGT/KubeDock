"""Standalone, headless SSH runtime for the KubeDock browser application.

Credentials and live SSH clients are held in memory only. Host keys must already
be trusted in the server user's OpenSSH known_hosts file; unknown keys are
rejected rather than silently accepted.
"""
from __future__ import annotations

import io
import json
import os
import posixpath
import shlex
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable

import paramiko


class RuntimeErrorBase(Exception):
    """Base exception for safe runtime errors."""


class NotConnected(RuntimeErrorBase):
    pass


class UnsafeOperation(RuntimeErrorBase):
    pass


@dataclass
class SSHConnection:
    id: str
    host: str
    port: int
    username: str
    client: paramiko.SSHClient
    owner: str = ""
    connected_at: float = field(default_factory=time.time)
    lock: threading.RLock = field(default_factory=threading.RLock)


class SSHRuntime:
    """Thread-safe registry of explicitly-created SSH sessions."""

    def __init__(self, owner: Callable[[], str] = lambda: "local") -> None:
        # Returns the user making the current request. Sessions are private to them.
        self._owner = owner
        self._connections: dict[str, SSHConnection] = {}
        self._pending: dict[tuple[str, int], int] = {}
        self._lock = threading.RLock()

    def connect(
        self, *, host: str, port: int = 22, username: str,
        password: str | None = None, private_key: str | None = None,
        passphrase: str | None = None, timeout: float = 12.0,
    ) -> dict[str, Any]:
        host = str(host or "").strip()
        username = str(username or "").strip()
        if not host or len(host) > 253 or any(c.isspace() for c in host):
            raise ValueError("A valid SSH hostname or IP address is required")
        if not username or len(username) > 128:
            raise ValueError("A valid SSH username is required")
        if not 1 <= int(port) <= 65535:
            raise ValueError("SSH port must be between 1 and 65535")
        if not password and not private_key:
            raise ValueError("Provide a password or a private key")
        owner = self._owner()
        if not owner:
            raise NotConnected("Sign in before connecting to a host")
        client = paramiko.SSHClient()
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        connect_args: dict[str, Any] = {
            "hostname": host, "port": int(port), "username": username,
            "timeout": min(max(float(timeout), 3.0), 30.0),
            "banner_timeout": min(max(float(timeout), 3.0), 30.0),
            "auth_timeout": min(max(float(timeout), 3.0), 30.0),
            "allow_agent": not bool(password or private_key),
            "look_for_keys": not bool(password or private_key),
        }
        if password:
            connect_args["password"] = password
        if private_key:
            key_file = io.StringIO(private_key)
            parsed = None
            errors = []
            for key_type in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
                key_file.seek(0)
                try:
                    parsed = key_type.from_private_key(key_file, password=passphrase)
                    break
                except Exception as exc:
                    errors.append(exc)
            if parsed is None:
                raise ValueError("The supplied private key is invalid or unsupported")
            connect_args["pkey"] = parsed
        host_key = (host.lower(), int(port))
        with self._lock:
            active_for_host = sum(
                1 for item in self._connections.values()
                if item.owner == owner and item.host.lower() == host.lower() and item.port == int(port)
            )
            pending_for_host = self._pending.get(host_key, 0)
            if active_for_host + pending_for_host >= 5:
                raise ValueError("A maximum of five SSH sessions per remote host is allowed")
            if len(self._connections) + sum(self._pending.values()) >= 25:
                raise ValueError("The web runtime has reached its 25-session limit")
            self._pending[host_key] = pending_for_host + 1
        try:
            client.connect(**connect_args)
            transport = client.get_transport()
            if transport is None or not transport.is_active():
                raise RuntimeError("SSH transport did not become active")
            connection = SSHConnection(
                id=uuid.uuid4().hex, host=host, port=int(port),
                username=username, client=client, owner=owner,
            )
            with self._lock:
                self._connections[connection.id] = connection
            return self.describe(connection)
        except Exception:
            client.close()
            raise
        finally:
            with self._lock:
                pending = self._pending.get(host_key, 1) - 1
                if pending > 0:
                    self._pending[host_key] = pending
                else:
                    self._pending.pop(host_key, None)

    def get(self, connection_id: str) -> SSHConnection:
        with self._lock:
            connection = self._connections.get(str(connection_id))
        if connection is None or connection.owner != self._owner():
            raise NotConnected("SSH connection not found")
        transport = connection.client.get_transport()
        if transport is None or not transport.is_active():
            self.disconnect(connection.id)
            raise NotConnected("SSH connection is no longer active")
        return connection

    @staticmethod
    def describe(connection: SSHConnection) -> dict[str, Any]:
        return {
            "id": connection.id, "host": connection.host,
            "port": connection.port, "username": connection.username,
            "connected_at": connection.connected_at, "status": "connected",
        }

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            owner = self._owner()
            items = [item for item in self._connections.values() if item.owner == owner]
        result = []
        stale = []
        for item in items:
            try:
                transport = item.client.get_transport()
                if transport and transport.is_active():
                    result.append(self.describe(item))
                else:
                    stale.append(item.id)
            except Exception:
                stale.append(item.id)
        for connection_id in stale:
            self.disconnect(connection_id)
        return result

    def disconnect(self, connection_id: str) -> None:
        with self._lock:
            connection = self._connections.get(str(connection_id))
            if connection is None or connection.owner != self._owner():
                return
            del self._connections[connection.id]
        if connection:
            connection.client.close()

    def close(self) -> None:
        with self._lock:
            items = list(self._connections.values())
            self._connections.clear()
        for item in items:
            try:
                item.client.close()
            except Exception:
                pass

    def execute(
        self, connection_id: str, command: str, *, timeout: int = 30,
        input_data: bytes | None = None, max_output: int = 2_000_000,
    ) -> dict[str, Any]:
        connection = self.get(connection_id)
        if not isinstance(command, str) or not command.strip() or len(command) > 16_384:
            raise ValueError("Command is empty or too long")
        timeout = max(1, min(int(timeout), 120))
        with connection.lock:
            stdin, stdout, stderr = connection.client.exec_command(
                command, timeout=timeout, get_pty=False
            )
            channel = stdout.channel
            out_chunks: list[bytes] = []
            err_chunks: list[bytes] = []
            out_size = 0
            err_size = 0
            deadline = time.monotonic() + timeout
            try:
                if input_data is not None:
                    stdin.write(input_data)
                    stdin.flush()
                    channel.shutdown_write()
                while True:
                    if channel.recv_ready():
                        chunk = channel.recv(32768)
                        out_size += len(chunk)
                        if out_size > max_output:
                            raise RuntimeError("Remote command output exceeded the response limit")
                        out_chunks.append(chunk)
                    if channel.recv_stderr_ready():
                        chunk = channel.recv_stderr(32768)
                        if err_size < 256_000:
                            err_chunks.append(chunk[:256_000 - err_size])
                            err_size += len(chunk)
                    if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Remote command timed out after {timeout} seconds")
                    time.sleep(0.01)
                code = channel.recv_exit_status()
                out = b"".join(out_chunks)
                err = b"".join(err_chunks)
            except Exception:
                channel.close()
                raise
            finally:
                for stream in (stdin, stdout, stderr):
                    try:
                        stream.close()
                    except Exception:
                        pass
        return {
            "exit_code": int(code),
            "stdout": out.decode("utf-8", errors="replace"),
            "stderr": err.decode("utf-8", errors="replace"),
        }

    def sftp(self, connection_id: str):
        connection = self.get(connection_id)
        return connection, connection.client.open_sftp()


def safe_remote_path(path: str, root: str) -> str:
    """Resolve a POSIX path beneath a configured root without traversal."""
    root = posixpath.normpath(root or ".")
    if not root.startswith("/"):
        raise ValueError("File root must be an absolute remote path")
    candidate = path or root
    if not candidate.startswith("/"):
        candidate = posixpath.join(root, candidate)
    normalized = posixpath.normpath(candidate)
    if normalized != root and not normalized.startswith(root.rstrip("/") + "/"):
        raise UnsafeOperation("Path is outside the configured file-manager root")
    return normalized


def json_command(runtime: SSHRuntime, connection_id: str, command: str) -> Any:
    result = runtime.execute(connection_id, command, timeout=45)
    if result["exit_code"] != 0:
        raise RuntimeError(result["stderr"].strip() or result["stdout"].strip() or "Remote command failed")
    try:
        return json.loads(result["stdout"])
    except json.JSONDecodeError as exc:
        raise RuntimeError("Remote command returned invalid JSON") from exc
