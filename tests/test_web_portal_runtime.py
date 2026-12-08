"""Unit tests for the standalone web runtime's safety primitives."""
import unittest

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


class SSHRuntimeTests(unittest.TestCase):
    def test_credentials_are_required_before_network_access(self):
        runtime = SSHRuntime()
        with self.assertRaisesRegex(ValueError, "password or a private key"):
            runtime.connect(host="127.0.0.1", username="test")


if __name__ == "__main__":
    unittest.main()
