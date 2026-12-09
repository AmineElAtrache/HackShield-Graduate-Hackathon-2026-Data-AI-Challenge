import hashlib
import tempfile
import unittest
from pathlib import Path
from src.vericlaim.specialists.vision.replay import replay,validate_result


class VisionReplayTests(unittest.TestCase):
    def test_hash_and_revision_bind_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"photo"
            path.write_bytes(b"fixture")
            source={"schema_version":1,"status":"no_detection","profile":"live","detections":[],
                    "semantic_observations":[],"evidences":[],"run_id":"original","detector_sha256":"revision",
                    "content_sha256":hashlib.sha256(b"fixture").hexdigest()}
            restored=replay(source,path,"revision")
            self.assertEqual(restored["profile"],"replay")
            self.assertEqual(source["profile"],"live")
            self.assertEqual(restored["recorded_run_id"],source["run_id"])
            with self.assertRaises(ValueError):replay(source,path,"other")
            source["configuration"]={"device":"dml","semantic_revision":"first"}
            self.assertEqual(replay(source,path,"revision",dict(source["configuration"]))["profile"],"replay")
            with self.assertRaises(ValueError):replay(source,path,"revision")
            with self.assertRaises(ValueError):replay(source,path,"revision",{"device":"dml","semantic_revision":"second"})
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):replay(source,path,"revision")

    def test_rejects_bad_geometry_and_unknown_region_reference(self):
        result={"schema_version":1,"status":"ok","profile":"fixture","evidences":[],
                "detections":[{"region_id":"region-0","bbox_xyxy":[.2,.3,.1,.4],"confidence":.7}],
                "semantic_observations":[]}
        with self.assertRaises(ValueError):validate_result(result)
        result["detections"][0]["bbox_xyxy"]=[.1,.2,.3,.4]
        result["semantic_observations"]=[{"region_id":"region-9"}]
        with self.assertRaises(ValueError):validate_result(result)
