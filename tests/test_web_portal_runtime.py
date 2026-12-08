"""Unit tests for the standalone web runtime's safety primitives."""
import sys
import unittest

from fastapi import HTTPException
from web_portal.api import _ensure_mutable_namespace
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

    def test_system_namespaces_are_protected_from_mutations(self):
        for namespace in ("kube-system", "kube-public", "kube-node-lease", "openshift-apps"):
            with self.assertRaises(HTTPException):
                _ensure_mutable_namespace(namespace)

    def test_application_namespace_is_allowed(self):
        self.assertEqual(_ensure_mutable_namespace("production"), "production")


class SSHRuntimeTests(unittest.TestCase):
    def test_credentials_are_required_before_network_access(self):
        runtime = SSHRuntime()
        with self.assertRaisesRegex(ValueError, "password or a private key"):
            runtime.connect(host="127.0.0.1", username="test")


if __name__ == "__main__":
    unittest.main()
