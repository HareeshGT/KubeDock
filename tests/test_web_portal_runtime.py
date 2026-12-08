"""Unit tests for the standalone web runtime's safety primitives."""
import os
import posixpath
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from web_portal import api as web_api
from web_portal.api import _ensure_mutable_namespace, _require_admin, _require_operator, _safe_sftp_path
from web_portal.app import app
from web_portal.runtime import SSHRuntime, UnsafeOperation, safe_remote_path


class SafeRemotePathTests(unittest.TestCase):
    def test_relative_path_is_scoped_to_root(self):
        self.assertEqual(
            safe_remote_path("projects/demo", "/home/runner"),
            "/home/runner/projects/demo",
        )

    def test_root_is_returned_for_empty_path(self):
        self.assertEqual(safe_remote_path("", "/home/runner"), "/home/runner")

    def test_absolute_path_inside_root_is_allowed(self):
        self.assertEqual(
            safe_remote_path("/home/runner/work/file.txt", "/home/runner"),
            "/home/runner/work/file.txt",
        )

    def test_parent_traversal_is_rejected(self):
        with self.assertRaises(UnsafeOperation):
            safe_remote_path("../../etc/passwd", "/home/runner")

    def test_absolute_path_outside_root_is_rejected(self):
        with self.assertRaises(UnsafeOperation):
            safe_remote_path("/etc/passwd", "/home/runner")

    def test_prefix_collision_is_rejected(self):
        with self.assertRaises(UnsafeOperation):
            safe_remote_path("/home/runner-evil/file", "/home/runner")


class WebPortalBoundaryTests(unittest.TestCase):
    def test_standalone_app_does_not_import_qt(self):
        self.assertEqual(app.title, "KubeDock Web")
        self.assertNotIn("PyQt5", sys.modules)

    def test_api_routes_are_registered(self):
        paths = {route.path for route in app.routes}
        self.assertIn("/api/health", paths)
        self.assertIn("/api/connections", paths)
        self.assertIn("/api/kubernetes/{resource}", paths)
        self.assertIn("/api/kubernetes/apply", paths)
        self.assertIn("/api/kubernetes/apply-yaml", paths)
        self.assertIn("/api/kubernetes/resources/{resource}/{name}", paths)
        self.assertIn("/api/kubernetes/contexts/{name}", paths)
        self.assertIn("/api/kubernetes/contexts/register", paths)
        self.assertIn("/api/kubernetes/contexts/delete", paths)
        self.assertIn("/api/docker/build", paths)
        self.assertIn("/api/docker/containers/create", paths)
        self.assertIn("/api/docker/compose", paths)
        self.assertIn("/api/system/identity", paths)
        self.assertIn("/api/system/{kind}", paths)
        self.assertIn("/api/system/process/terminate", paths)
        self.assertIn("/api/system/service", paths)
        self.assertIn("/api/system/power", paths)
        self.assertIn("/api/terminal/execute", paths)
        self.assertIn("/api/preferences", paths)
        self.assertIn("/api/terminal/ws", paths)

    def test_system_namespaces_are_protected_from_mutations(self):
        for namespace in ("kube-system", "kube-public", "kube-node-lease", "openshift-apps"):
            with self.assertRaises(HTTPException):
                _ensure_mutable_namespace(namespace)

    def test_application_namespace_is_allowed(self):
        self.assertEqual(_ensure_mutable_namespace("production"), "production")


class RemoteSymlinkTests(unittest.TestCase):
    class FakeSFTP:
        def normalize(self, path):
            normalized = posixpath.normpath(path)
            if normalized == "/home/runner/outside-link":
                return "/etc"
            return normalized

    def test_symlink_escape_is_rejected(self):
        with self.assertRaises(UnsafeOperation):
            _safe_sftp_path(self.FakeSFTP(), "outside-link", "/home/runner")

    def test_in_root_path_is_allowed(self):
        self.assertEqual(
            _safe_sftp_path(self.FakeSFTP(), "project/file.txt", "/home/runner"),
            "/home/runner/project/file.txt",
        )


class RoleBoundaryTests(unittest.TestCase):
    def test_viewer_cannot_mutate(self):
        request = SimpleNamespace(state=SimpleNamespace(role="viewer"))
        with self.assertRaises(HTTPException):
            _require_operator(request)

    def test_operator_can_mutate_but_cannot_use_admin_shell(self):
        request = SimpleNamespace(state=SimpleNamespace(role="operator"))
        _require_operator(request)
        with self.assertRaises(HTTPException):
            _require_admin(request)

    def test_admin_can_mutate_and_use_admin_capabilities(self):
        request = SimpleNamespace(state=SimpleNamespace(role="admin"))
        _require_operator(request)
        _require_admin(request)


class WebAPIRoleTests(unittest.TestCase):
    def test_viewer_can_read_settings_but_cannot_create_ssh_sessions(self):
        token = "v" * 48
        users = {"read-only": {"token": token, "role": "viewer"}}
        with patch.object(web_api, "_USER_TOKENS", users), patch.object(web_api, "_TOKEN", ""):
            with TestClient(app, base_url="https://testserver") as client:
                headers = {"Authorization": "Bearer " + token}
                settings = client.get("/api/settings", headers=headers)
                self.assertEqual(settings.status_code, 200)
                self.assertEqual(settings.json()["access_role"], "viewer")
                response = client.post(
                    "/api/connections",
                    headers=headers,
                    json={"host": "127.0.0.1", "username": "viewer", "password": "not-used"},
                )
                self.assertEqual(response.status_code, 403)

    def test_operator_cannot_use_administrator_terminal(self):
        token = "o" * 48
        users = {"ops": {"token": token, "role": "operator"}}
        with patch.object(web_api, "_USER_TOKENS", users), patch.object(web_api, "_TOKEN", ""):
            with TestClient(app, base_url="https://testserver") as client:
                response = client.post(
                    "/api/terminal/execute",
                    params={"connection_id": "no-session", "command": "id", "confirm": "true"},
                    headers={"Authorization": "Bearer " + token},
                )
                self.assertEqual(response.status_code, 403)

    def test_invalid_token_is_rejected(self):
        with patch.object(web_api, "_USER_TOKENS", {}), patch.object(web_api, "_TOKEN", "a" * 48):
            with TestClient(app, base_url="https://testserver") as client:
                response = client.get("/api/settings", headers={"Authorization": "Bearer " + "b" * 48})
                self.assertEqual(response.status_code, 401)


class WebPortalStaticTests(unittest.TestCase):
    def test_browser_application_and_assets_are_served(self):
        with TestClient(app, base_url="https://testserver") as client:
            page = client.get("/")
            script = client.get("/assets/app.js")
            stylesheet = client.get("/assets/style.css")
            self.assertEqual(page.status_code, 200)
            self.assertIn("KubeDock", page.text)
            self.assertEqual(script.status_code, 200)
            self.assertIn("renderKubernetes", script.text)
            self.assertEqual(stylesheet.status_code, 200)


class ServerSideConfirmationTests(unittest.TestCase):
    def test_file_mutations_require_server_side_confirmation(self):
        token = "f" * 48
        users = {"admin": {"token": token, "role": "admin"}}
        headers = {"Authorization": "Bearer " + token}
        requests = [
            ("/api/files/write?connection_id=missing", {"path": "/tmp/file", "content": "x"}),
            ("/api/files/upload?connection_id=missing", {"path": "/tmp/file", "content_base64": ""}),
            ("/api/files/mkdir?connection_id=missing", {"path": "/tmp/folder"}),
            ("/api/files/delete?connection_id=missing", {"path": "/tmp/file"}),
            ("/api/files/rename?connection_id=missing", {"source": "/tmp/a", "destination": "/tmp/b"}),
        ]
        with patch.object(web_api, "_USER_TOKENS", users), patch.object(web_api, "_TOKEN", ""):
            with TestClient(app, base_url="https://testserver") as client:
                for url, body in requests:
                    with self.subTest(url=url):
                        response = client.post(url, headers=headers, json=body)
                        self.assertEqual(response.status_code, 400)
                        self.assertIn("confirmation", response.json()["detail"].lower())

    def test_terminal_command_is_post_body_and_requires_confirmation(self):
        token = "t" * 48
        users = {"admin": {"token": token, "role": "admin"}}
        headers = {"Authorization": "Bearer " + token}
        with patch.object(web_api, "_USER_TOKENS", users), patch.object(web_api, "_TOKEN", ""), patch.dict(os.environ, {"KUBEDOCK_WEB_ALLOW_SHELL": "1"}):
            with TestClient(app, base_url="https://testserver") as client:
                response = client.post(
                    "/api/terminal/execute?connection_id=missing",
                    headers=headers,
                    json={"command": "id"},
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("confirmation", response.json()["detail"].lower())


class SSHRuntimeTests(unittest.TestCase):
    def test_credentials_are_required_before_network_access(self):
        runtime = SSHRuntime()
        with self.assertRaisesRegex(ValueError, "password or a private key"):
            runtime.connect(host="127.0.0.1", username="test")


if __name__ == "__main__":
    unittest.main()
