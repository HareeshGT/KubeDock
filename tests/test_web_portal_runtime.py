"""Unit tests for the standalone web runtime's safety primitives."""
import posixpath
import sys
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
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
        self.assertIn("/api/docker/build", paths)
        self.assertIn("/api/terminal/execute", paths)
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


class SSHRuntimeTests(unittest.TestCase):
    def test_credentials_are_required_before_network_access(self):
        runtime = SSHRuntime()
        with self.assertRaisesRegex(ValueError, "password or a private key"):
            runtime.connect(host="127.0.0.1", username="test")


if __name__ == "__main__":
    unittest.main()
