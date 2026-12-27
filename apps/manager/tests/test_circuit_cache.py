"""The local supplement is optional and must not replace built-in geometry."""
import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import circuit_cache as cache


class CircuitFiles(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.reset)
        self.profile = Path(folder.name)
        self.path = self.profile / 'Pitwall' / 'extra-circuits.json.gz'
        self.path.parent.mkdir()
        env = patch.dict(os.environ, LOCALAPPDATA=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.reset()

    @staticmethod
    def reset():
        cache.catalog.cache_clear()
        cache.packets.cache_clear()

    def test_supplement(self):
        self.assertEqual(len(cache.catalog()), 389)
        original = cache.packets(168)
        alt = cache.catalog()[523]
        row = dict(id=80001, name="Test GP", path="test gp", venue="Test", points=alt)
        self.path.write_bytes(gzip.compress(json.dumps([
            row, dict(row, id=168), dict(row, id=80002, points=[0]*512),
            dict(row, id=80003, path="bad|name"), dict(row, points=cache.catalog()[168]),
        ]).encode()))
        self.reset()
        self.assertEqual(len(cache.catalog()), 390)
        self.assertEqual(cache.catalog()[80001], alt)
        self.assertEqual(cache.packets(168), original)
        self.assertEqual(cache.packets(80001)[1].count(b"MAP1|80001|"), 4)

    def test_corrupt_supplement(self):
        for invalid in (b'bad', gzip.compress(b'[{}'), gzip.compress(b' ' * (8*1024*1024+1))):
            self.path.write_bytes(invalid)
            self.reset()
            self.assertEqual(len(cache.catalog()), 389)
            self.assertEqual(cache.packets(168)[0], 168)
