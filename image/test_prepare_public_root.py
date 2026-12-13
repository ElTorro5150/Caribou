"""Security regression checks for offline image path confinement."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

source = Path(__file__).with_name('prepare-public-root.py')
spec = importlib.util.spec_from_file_location('prepare_public_root', source)
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)

class PathConfinementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base/'candidate'
        self.root.mkdir()
        stage.ROOT = self.root

    def test_parent_traversal_refused(self):
        for value in ('../outside', '/etc/shadow', 'etc/../../outside'):
            with self.assertRaises(ValueError):
                stage.path(value)

    def test_symlink_ancestor_refused_without_changing_outside(self):
        outside = self.base/'outside'
        outside.mkdir()
        sentinel = outside/'sentinel'
        sentinel.write_text('unchanged')
        (self.root/'etc').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            stage.write('etc/sentinel', 'changed')
        self.assertEqual(sentinel.read_text(), 'unchanged')

    def test_final_output_symlink_refused(self):
        outside = self.base/'outside'
        outside.write_text('unchanged')
        (self.root/'target').symlink_to(outside)
        with self.assertRaises(RuntimeError):
            stage.write('target', 'changed')
        self.assertEqual(outside.read_text(), 'unchanged')

    def test_hardlinked_output_refused(self):
        outside = self.base/'outside'
        outside.write_text('unchanged')
        os.link(outside, self.root/'target')
        with self.assertRaises(RuntimeError):
            stage.write('target', 'changed')
        self.assertEqual(outside.read_text(), 'unchanged')

    def test_remove_symlink_does_not_follow_it(self):
        outside = self.base/'outside'
        outside.mkdir()
        (outside/'sentinel').write_text('unchanged')
        (self.root/'link').symlink_to(outside, target_is_directory=True)
        stage.remove('link')
        self.assertEqual((outside/'sentinel').read_text(), 'unchanged')
        self.assertFalse((self.root/'link').exists())

if __name__ == '__main__':
    unittest.main()
