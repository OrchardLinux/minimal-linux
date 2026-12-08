import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('minimal_build', PROJECT / 'build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class Components(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'source').mkdir()
        self.args = [sys.executable, str(PROJECT / 'pin_components.py')]
        for role in ('splash', 'logo', 'busybox', 'dropbear', 'dropbearkey'):
            p = self.root / 'source' / role
            p.write_bytes(role.encode())
            self.args += ['--' + role, str(p)]
        self.args += ['--output', str(self.root / 'copied')]

    def run_pin(self):
        return subprocess.run(self.args, capture_output=True, text=True)

    def test_independent_copies_and_digest_verification(self):
        result = self.run_pin()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = self.root / 'copied/inputs.json'
        files, record = build.verify_inputs(receipt)
        original = self.root / 'source/busybox'
        original.write_bytes(b'changed after pinning')
        self.assertEqual(files['busybox'].read_bytes(), b'busybox')
        files['busybox'].write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            build.verify_inputs(receipt)

    def test_rejects_symlink_inputs(self):
        p = self.root / 'source/busybox'
        p.unlink()
        p.symlink_to('dropbear')
        self.assertNotEqual(self.run_pin().returncode, 0)
        self.assertFalse((self.root / 'copied').exists())

    def test_orchards_boot_chain_is_not_pinned(self):
        """The release carries no m1n1 or Pongo: the installer takes them from the chosen orchard build."""
        loader = self.root / 'source/m1n1'
        loader.write_bytes(b'm1n1')
        result = subprocess.run([*self.args[:-2], '--loader', str(loader), *self.args[-2:]], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'copied').exists())

    def test_refuses_overwriting_existing_output(self):
        self.assertEqual(self.run_pin().returncode, 0)
        self.assertNotEqual(self.run_pin().returncode, 0)


if __name__ == '__main__':
    unittest.main()
