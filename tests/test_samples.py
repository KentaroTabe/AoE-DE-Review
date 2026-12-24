import json
import tempfile
import unittest
from pathlib import Path

from aoe_review import samples


class Samples(unittest.TestCase):
    def test_missing_samples_are_explained(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(SystemExit, "x.json.*公開"):
                samples.load("x.json", d)
            (Path(d) / "x.json").write_text(json.dumps({"a": 1}))
            self.assertEqual(samples.load("x.json", d), {"a": 1})
