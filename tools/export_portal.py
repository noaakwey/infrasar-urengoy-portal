"""Build public diagnostic assets from verified StaMPS outputs. No raw GNSS is exported."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from priority import build_priorities

MASTER = "2020-12-25"
CHECK_EPOCH = "2021-05-18"
STATION_PS = 93472
PUBLIC_BASE = "e653d6afa76524211e2c31ca3f1e34307d11f903"
QUALITY_THRESHOLD = 0.55
COLUMNS = [
    "ps_id", "longitude_deg", "latitude_deg", "gamma", "velocity_los_mm_year",
    "last_los_mm", "mask_sensitivity_rms_mm", "scene_series_mm", "mask_series_mm", "priority_area_id", "priority", "observation"
]


def read_export(path):
    with np.load(path / "results/timeseries_full.npz") as f:
        ids, dates, series = (f[name].copy() for name in ("ps_index", "date_labels", "disp_mm"))
    with (path / "results/ps_mean_v.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    np.testing.assert_array_equal(ids, [int(x["ps_index"]) for x in rows])
    assert np.all(np.diff(ids) > 0)
    assert series.shape == (len(ids), len(dates))
    assert list(dates) == sorted(set(dates))
    coordinates = np.array([(float(r["lon"]), float(r["lat"])) for r in rows])
    assert np.all(np.isfinite(coordinates))
    velocity = np.array([float(r["velocity_mm_yr"]) for r in rows])
    return ids, dates, series.astype(float), coordinates, velocity


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def centered(matrix, epoch):
    return matrix - matrix[:, [epoch]]


def finite_round(value, digits):
    return round(float(value), digits) if np.isfinite(value) else None


def match_epochs(gnss_path, ids, dates, primary, masked):
    """Compare apparent scene-referenced LOS at nearest PS with same-station PPP."""
    models = {
        "PRIDE": "pride_gps_cal_tides",
        "RTKLIB": "rtk_igs_gps_cal_tides",
    }
    with gnss_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    obs = {
        label: {r["date"]: float(r["epoch0_LOS_mm"]) for r in rows if r["variant"] == variant}
        for label, variant in models.items()
    }
    positions = np.array([i for i, date in enumerate(dates) if all(date in series for series in obs.values())])
    date_labels = dates[positions].tolist()
    assert len(positions) == 12 and date_labels[0] == CHECK_EPOCH
    matches = np.flatnonzero(ids == STATION_PS)
    assert len(matches) == 1
    estimates = {}
    for name, estimate in (("full", primary), ("mask", masked)):
        los = estimate[matches.item(), positions]
        differences = {}
        for label, series in obs.items():
            data = np.array([series[d] for d in date_labels])
            err = (los - los[0]) - (data - data[0])
            differences[label] = {
                "rmse_mm": finite_round(np.sqrt(np.mean(err**2)), 2),
                "rmse_last_six_mm": finite_round(np.sqrt(np.mean(err[-6:]**2)), 2),
                "pearson_r": finite_round(np.corrcoef(los, data)[0, 1],2),
            }
        estimates[name] = differences
    pride, rtk = (np.array([obs[label][d] for d in date_labels]) for label in models)
    shared_error = (pride - pride[0]) - (rtk - rtk[0])
    return {
        "ps_id": STATION_PS, "common_count": len(date_labels), "dates": date_labels,
        "zero_epoch": CHECK_EPOCH, "pride_rtklib_rmse_mm": finite_round(np.sqrt(np.mean(shared_error**2)), 2),
        "rmse": estimates,
    }


def prior_gnss_check(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        selected = [r for r in csv.DictReader(stream)
                    if (r["variant"],r["stage"],r["ps"],r["reference"],r["sample"]) ==
                       ("ERA5","VD",str(STATION_PS),"scene_mean","all12")]
    assert {r["gnss"] for r in selected} == {"PRIDE","RTKLIB"} and all(r["n"] == "12" for r in selected)
    return {r["gnss"]:{"rmse_mm":round(float(r["rmse_mm"]),2),"pearson_r":round(float(r["pearson_r"]),2)}
            for r in selected}

def closure_summary(path):
    groups = load_json(path / "closure_cluster_QA.json")
    results = []
    for label, source in (("03–15.09.2021", "sep"), ("15.09–09.10.2021", "oct")):
        value = next(iter(load_json(path / f"closure_summary_{source}.json").values()))
        group = list(groups.values())[len(results)]
        results.append({
            "pair": label, "method": "SNAP IW2 ESD",
            "supported_ps": value["quality_wrap"]["n"],
            "median_abs_wrapped_rad": finite_round(value["quality_wrap"]["median_abs"], 3),
            "target_closure_eligible": value["target_eligible"],
            "ps_93472_long_edge_coherence": [finite_round(value["coherence_target"][i], 3) for i in (0,2)],
            "local_aoi_cluster_ps": group["accepted_excluding_refs"],
            "local_aoi_full_zero": group["raw_zero"], "local_aoi_mask_zero": group["mask_zero"],
        })
    assert all(not row["target_closure_eligible"] for row in results)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("primary", "mask", "archive", "closure", "ppp", "dest"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--historical-check", type=Path, required=True)
    args = parser.parse_args()
    ids, dates, raw, coordinates, velocity = read_export(args.primary)
    reduced, dates_mask, masked, xy_mask, _ = read_export(args.mask)
    np.testing.assert_array_equal(dates, dates_mask)
    assert len(dates) == 45 and dates[0] == "2020-01-12" and dates[-1] == "2021-12-20"
    assert len(ids) == 24285 and len(reduced) == 15904
    selected = np.searchsorted(ids, reduced)
    np.testing.assert_array_equal(ids[selected], reduced)
    np.testing.assert_array_equal(coordinates[selected], xy_mask)
    assert 65.5 < np.min(coordinates[:,1]) < np.max(coordinates[:,1]) < 66.6
    assert 75.5 < np.min(coordinates[:,0]) < np.max(coordinates[:,0]) < 78.0
    with np.load(args.archive) as archive:
        np.testing.assert_array_equal(ids, archive["keep_indices"])
        gamma = archive["coh_ps"].copy()
    np.testing.assert_array_equal(ids[gamma >= QUALITY_THRESHOLD], reduced)
    assert np.all(np.isfinite(gamma)) and np.all((gamma >= 0) & (gamma <= 1))
    for directory in (args.primary,args.mask):
        with np.load(directory / "stage7_scla_velocity.npz") as scla:
            diag = np.diag(scla["ifg_vcm"])
            assert len(diag) == 45 and diag.min() == 0 and np.ptp(diag) > 0.1
    atmosphere = load_json(args.primary / "stage5_atmosphere.json")
    utc = atmosphere["acquisition_datetimes"]
    assert atmosphere["applied"] and len(utc) == 45
    assert all(t.startswith(date+"T01:22:") for date,t in zip(dates,utc))
    with np.load(args.primary / "stage5_atmosphere.npz") as p:
        assert 1.0 < p["zenith_delay_m"].min() < p["zenith_delay_m"].max() < 5.0
    proc = load_json(args.primary/"pipeline_summary.json")
    assert proc["stage6"]["method"] == "snaphu" and proc["stage4"]["kept"] == 24285
    assert np.max(np.abs(np.nanmean(raw, axis=0))) < .001
    epoch = np.flatnonzero(dates == MASTER).item()
    scene = centered(raw, epoch)
    masked_series = centered(masked, epoch)
    # Fixed display reference is the export's whole scene. For sensitivity both solutions
    # use the same retained PS subset, centred at every epoch before taking differences.
    baseline_subset = scene[selected]
    baseline_offset = np.nanmean(baseline_subset, axis=0)
    mask_offset = np.nanmean(masked_series, axis=0)
    reference_baseline = baseline_subset - baseline_offset
    reference_masked = masked_series - mask_offset
    validation = match_epochs(args.ppp, reduced, dates, reference_baseline, reference_masked)
    validation["historical"] = prior_gnss_check(args.historical_check)
    closure = closure_summary(args.closure)
    support = np.all(np.isfinite(reference_baseline) & np.isfinite(reference_masked), axis=1)
    rms = np.full(len(reduced),np.nan)
    rms[support] = np.sqrt(np.mean((reference_baseline[support] - reference_masked[support])**2,axis=1))
    priority, areas, assignments = build_priorities(ids, coordinates, selected, reference_baseline, reference_masked, dates)
    loc = dict(zip(selected.tolist(), range(len(selected))))
    rows = []
    features = []
    for i, ps in enumerate(ids):
        lon, lat = coordinates[i].tolist()
        j = loc.get(i)
        gamma_value = finite_round(gamma[i], 3)
        trend = finite_round(velocity[i], 2)
        last = finite_round(scene[i,-1], 1)
        sensitivity = finite_round(rms[j],1) if j is not None else None
        area_id, priority_class, observation = assignments[int(ps)]
        rows.append([int(ps), round(lon,8), round(lat,8), gamma_value, trend, last, sensitivity,
                     [finite_round(x,1) for x in scene[i]],
                     [finite_round(x,1) for x in reference_masked[j]] if j is not None else None,
                     area_id, priority_class, observation])
        features.append({"type":"Feature","geometry":{"type":"Point","coordinates":[round(lon,8),round(lat,8)]},
                         "properties":{
                            "ps_id":int(ps), "gamma":gamma_value, "velocity_los_mm_year":trend,
                            "last_los_mm":last, "mask_sensitivity_rms_mm":sensitivity,
                            "in_gamma_mask":j is not None, "interpretation":"diagnostic_relative_los",
                            "reference_validated":False,"zero_epoch":MASTER,
                            "priority_area_id":area_id,"area_inspection_priority":priority_class,"area_observation":observation,
                         }})
    metadata = {
        "schema_version":3, "territory":"Новый Уренгой", "data_role":"diagnostic_relative_los",
        "source":{"sensor":"Sentinel-1B","track":151,"swath":"IW2","orbit":"descending",
                  "variant":"vd_u-dm","primary_processing":"SNAPHU and SCLA, archived PS selection reused",
                  "cold_start_status":"not_completed", "baseline_pages_commit":PUBLIC_BASE,
                  "pressure_conversion_verified":True,"iw2_actual_utc":utc,
                  "gamma_subset_applied_to_scla_weights":True,"trace_sha256":{
                      "primary_series":digest(args.primary/"results/timeseries_full.npz"),
                      "primary_velocity":digest(args.primary/"results/ps_mean_v.csv"),
                      "mask_series":digest(args.mask/"results/timeseries_full.npz"),
                      "archive_ps_selection":digest(args.archive),
                  }},
        "date_labels":dates.tolist(), "point_count":len(ids), "mask_point_count":len(reduced),
        "mask_comparable_series_count":int(support.sum()),"gamma_threshold":QUALITY_THRESHOLD,
        "spatial_reference":{"type":"scene_arithmetic_mean","point_count":len(ids),
                             "stable_reference_confirmed":False},
        "temporal_zero":MASTER,"los_sign":"positive_towards_satellite",
        "sensitivity_reference":{"type":"mean_of_common_ps_per_epoch","point_count":len(reduced),
                                 "base_scene_offset_mm":[finite_round(x,3) for x in baseline_offset]},
        "external_check":validation, "closure_check":closure,
        "affected_facilities_assessed":False, "inspection_priority":priority,
    }
    def save(name,data,compact=False):
        with (args.dest/name).open("w",encoding="utf-8",newline="\n") as f:
            json.dump(data,f,ensure_ascii=False,allow_nan=False,
                      separators=(",",":") if compact else None,indent=None if compact else 2)
            f.write("\n")
    save("portal_metadata.json",metadata)
    save("priority_areas.geojson",areas,True)
    save("velocity_points.geojson",{"type":"FeatureCollection","features":features},True)
    summary = {k:metadata[k] for k in (
        "schema_version","territory","data_role","date_labels","point_count","mask_point_count",
        "spatial_reference","temporal_zero","los_sign","closure_check","external_check","inspection_priority"
    )}
    summary["interpretation"] = (
        "Устойчивость опоры и движение сооружений не подтверждены. "
        "Приоритеты описывают воспроизводимый локальный контраст LOS для планирования обследования."
    )
    save("executive_summary.json",summary)
    with (args.dest/"portal_points.js").open("w",encoding="utf-8",newline="\n") as f:
        f.write("window.STAMPS_PORTAL_DATA=")
        json.dump({"columns":COLUMNS,"metadata":metadata,"points":rows,"areas":areas},f,ensure_ascii=False,
                  allow_nan=False,separators=(",",":"))
        f.write(";\n")
    print(json.dumps({"points":len(ids),"mask_points":len(reduced),"dates":len(dates),
                      "external":validation,"closure":closure,"priority":priority},ensure_ascii=False))


if __name__ == "__main__":
    main()
