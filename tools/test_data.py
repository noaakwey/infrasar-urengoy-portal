"""Validate the public data files without access to private inputs."""
import json
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT/name).read_text(encoding="utf-8-sig"))


class PortalData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.metadata = load("portal_metadata.json")
        cls.summary = load("executive_summary.json")
        text = (ROOT/"portal_points.js").read_text(encoding="utf-8-sig").strip()
        cls.payload = json.loads(text.removeprefix("window.STAMPS_PORTAL_DATA=").removesuffix(";"))
        cls.areas = load('priority_areas.geojson')['features']
        cls.features = load("velocity_points.geojson")["features"]

    def test_provenance_and_dates(self):
        m = self.metadata
        self.assertEqual(m, self.payload["metadata"])
        self.assertEqual(m["date_labels"], self.summary["date_labels"])
        self.assertEqual(len(m["date_labels"]), 45)
        self.assertEqual(m["date_labels"], sorted(set(m["date_labels"])))
        self.assertEqual((m["date_labels"][0],m["date_labels"][-1]),("2020-01-12","2021-12-20"))
        self.assertEqual(m["temporal_zero"], "2020-12-25")
        self.assertFalse(m["spatial_reference"]["stable_reference_confirmed"])
        self.assertEqual(m["source"]["cold_start_status"], "not_completed")
        self.assertFalse(m["affected_facilities_assessed"])

    def test_points_series_and_mask(self):
        m = self.metadata
        t = m["date_labels"].index(m["temporal_zero"])
        points = self.payload["points"]
        self.assertEqual(len(points), len(self.features))
        self.assertEqual(len({x[0] for x in points}), 24285)
        self.assertEqual(sum(x[8] is not None for x in points),15904)
        offset = m["sensitivity_reference"]["base_scene_offset_mm"]
        for row, feature in zip(points, self.features):
            ps, x, y, g, speed, last, rms, series, alternate, area_id, priority, observation = row
            prop = feature["properties"]
            self.assertEqual(feature["geometry"]["coordinates"],[x,y])
            self.assertEqual(ps, prop["ps_id"])
            self.assertEqual(rms, prop["mask_sensitivity_rms_mm"])
            self.assertEqual(speed, prop["velocity_los_mm_year"])
            self.assertEqual(prop["interpretation"], "diagnostic_relative_los")
            self.assertFalse(prop["reference_validated"])
            self.assertEqual(prop["in_gamma_mask"], alternate is not None)
            self.assertEqual(prop["priority_area_id"],area_id)
            self.assertEqual(prop["area_inspection_priority"],priority)
            self.assertEqual(prop["area_observation"],observation)
            self.assertEqual(len(series),45)
            self.assertEqual(series[t],0)
            self.assertEqual(series[-1],last)
            self.assertTrue(0 <= g <= 1)
            self.assertTrue(65.5 < y < 66.6 and 75.5 < x < 78)
            if alternate is None:
                self.assertIsNone(rms)
            else:
                self.assertEqual(len(alternate),45)
                self.assertEqual(alternate[t],0)
                if rms is not None:
                    reconstructed = math.sqrt(sum((u-o-v)**2 for u,o,v in zip(series,offset,alternate))/45)
                    self.assertAlmostEqual(rms, reconstructed, delta=0.16)

    def test_priority_counts_and_geometry(self):
        from collections import Counter
        areas = {a["properties"]["area_id"]:a for a in self.areas}
        self.assertEqual(len(areas),2254)
        self.assertEqual(self.metadata["schema_version"],3)
        self.assertEqual(self.payload["areas"]["features"],self.areas)
        priority = self.metadata["inspection_priority"]
        self.assertFalse(priority["exposure_known"])
        newcounts = {x["key"]:(x["areas"],x["points"]) for x in priority["categories"]}
        self.assertEqual(newcounts,{"survey":(0,0),"watch":(2,25),"low":(548,15951),"insufficient":(1704,8309)})
        pts = Counter(row[9] for row in self.payload["points"])
        counted = Counter()
        for key, a in areas.items():
            p = a["properties"]
            counted[p["priority"]] += 1
            geom = a["geometry"]["coordinates"][0]
            self.assertEqual(geom[0],geom[-1])
            self.assertEqual(pts[key], p["ps_total"])
            if p["priority"]=="watch":
                v=p["slopes_mm_year"]
                self.assertTrue(all(5 <= abs(i) < 10 for i in v))
                self.assertTrue(all(i*v[0] > 0 for i in v))
            if p["priority"]=="low":
                self.assertTrue(max(map(abs,p["slopes_mm_year"])) < 5)
        self.assertEqual(dict(counted),{k:n[0] for k,n in newcounts.items() if n[0]})
        self.assertEqual([x["changed_areas"] for x in priority["threshold_sensitivity"]],[99,0,85])

    def test_evidence_is_diagnostic(self):
        m = self.metadata
        v = m["external_check"]
        self.assertEqual(v["common_count"],12)
        self.assertEqual(v["zero_epoch"],"2021-05-18")
        self.assertEqual(v["pride_rtklib_rmse_mm"],6.72)
        self.assertEqual(v["historical"]["RTKLIB"],{"rmse_mm":22.62,"pearson_r":.21})
        self.assertEqual(v["rmse"]["full"]["PRIDE"]["pearson_r"],.42)
        self.assertEqual(v["rmse"]["full"]["PRIDE"]["rmse_mm"],23.43)
        self.assertEqual(v["rmse"]["mask"]["RTKLIB"]["rmse_mm"],10.52)
        self.assertEqual(m["closure_check"][0]["supported_ps"],1863)
        self.assertTrue(all(not row["target_closure_eligible"] for row in m["closure_check"]))
        self.assertTrue(all(row["local_aoi_full_zero"]>row["local_aoi_mask_zero"] for row in m["closure_check"]))


if __name__ == "__main__":
    unittest.main()
