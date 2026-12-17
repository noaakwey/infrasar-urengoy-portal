"""Transparent screening of repeatable local LOS contrasts.

Thresholds are operational screening rules, fixed independently of GNSS.
No claim about infrastructure exposure or absolute vertical motion is inferred.
"""
from collections import Counter, deque
import math

import numpy as np
from scipy.spatial import cKDTree

CELL_M = 250
ORIGIN_LON, ORIGIN_LAT = 76.5, 66.0
METERS_PER_DEG = 111_320
X_FACTOR = METERS_PER_DEG * math.cos(math.radians(ORIGIN_LAT))
MIN_PS = 3
MIN_RING_CELLS = 6
RINGS = ((500, 1500), (1000, 2500))
BANDS = (5, 10)
CLASSES = {
    "survey": ("Полевое обследование", "#733879"),
    "watch": ("Наблюдение", "#d79623"),
    "low": ("Низкий приоритет", "#538489"),
    "insufficient": ("Недостаточно данных", "#a6b0ba"),
}
SUPPORT = {
    "consistent": ("Пороговый класс согласуется", "#245d78"),
    "conflicting": ("Знак или класс меняются", "#ce802b"),
    "limited": ("Мало PS или опорных ячеек", "#a6b0ba"),
}


def coords(lonlat):
    return (lonlat - [ORIGIN_LON, ORIGIN_LAT]) * [X_FACTOR, METERS_PER_DEG]


def area_name(key):
    return "C%+d/%+d" % tuple(key)


def fit_slopes(y, t):
    tt = t - t.mean()
    return y @ tt / np.sum(tt * tt)


def four_connected(strong):
    """Connected groups of edge-adjacent, same-direction qualifying cells."""
    groups = {}
    seen = set()
    for key in sorted(strong):
        if key in seen:
            continue
        seen.add(key)
        stack = deque([key])
        group = []
        while stack:
            x, y = stack.popleft()
            group.append((x, y))
            for other in ((x-1,y), (x+1,y), (x,y-1), (x,y+1)):
                if other not in seen and strong.get(other) == strong[key]:
                    stack.append(other)
                    seen.add(other)
        if len(group) >= 2:
            cluster = "K-" + area_name(min(group))
            for item in group:
                groups[item] = cluster
    return groups


def evaluate(features, lower, upper):
    strong = {}
    outputs = {}
    for key, features_i in features.items():
        slopes, deletion = features_i["slopes"], features_i["deletion"]
        if slopes is None:
            outputs[key] = ("insufficient", "limited", "coverage")
            continue
        band = np.digitize(abs(slopes), [lower,upper])
        same_band = np.all(band == band[0])
        same_sign = abs(np.sign(slopes).sum()) == len(slopes)
        if not same_band or (band[0] != 0 and not same_sign):
            outputs[key] = ("insufficient", "conflicting", "reference_or_mask")
            continue
        if band[0] == 0:
            outputs[key] = ("low", "consistent", "weak")
        elif band[0] == 1:
            outputs[key] = ("watch", "consistent", "moderate")
        elif np.all(np.sign(deletion) == np.sign(slopes[0])) and np.all(abs(deletion) >= lower):
            strong[key] = int(np.sign(slopes[0]))
            outputs[key] = ("watch", "consistent", "isolated")
        else:
            outputs[key] = ("watch", "consistent", "epoch_sensitivity")
    clusters = four_connected(strong)
    for x in clusters:
        outputs[x] = ("survey", "consistent", "repeatable")
    return outputs, clusters


def build_priorities(ids, lonlat, selected, raw_common, mask_common, dates):
    """Derive the shared-PS cell medians and fixed ring contrasts on all 45 dates."""
    xy = coords(lonlat)
    grid_keys = [tuple(row) for row in np.floor(xy/CELL_M).astype(int)]
    members = {}
    for i, key in enumerate(grid_keys):
        members.setdefault(key,[]).append(i)
    paired = {}
    for j, i in enumerate(selected):
        if np.all(np.isfinite(raw_common[j])) and np.all(np.isfinite(mask_common[j])):
            paired.setdefault(grid_keys[i], []).append(j)
    keys = sorted(key for key,a in paired.items() if len(a)>=MIN_PS)
    assert keys
    xy_centers = (np.array(keys)+.5)*CELL_M
    values = np.stack([
        np.stack([np.median(raw_common[paired[key]],axis=0),
                  np.median(mask_common[paired[key]],axis=0)])
        for key in keys
    ])
    tree = cKDTree(xy_centers)
    idx = {k:i for i,k in enumerate(keys)}
    days = np.array(dates, dtype="datetime64[D]")
    t = (days-days[0]).astype("timedelta64[D]").astype(float)/365.25
    keep_quarter = [np.setdiff1d(np.arange(len(t)),cut) for cut in np.array_split(np.arange(len(t)),4)]
    features = {}
    for key in sorted(members):
        j = idx.get(key)
        rings = [0,0]
        slopes = deletion = None
        if j is not None:
            nearby = np.asarray(tree.query_ball_point(xy_centers[j], RINGS[-1][1]), dtype=int)
            distances = np.linalg.norm(xy_centers[j]-xy_centers[nearby],axis=1)
            ring_set = [nearby[(distances>=low)&(distances<=high)] for low,high in RINGS]
            rings = [len(r) for r in ring_set]
            if min(rings)>=MIN_RING_CELLS:
                signal = np.stack([values[j] - np.median(values[ring],axis=0) for ring in ring_set]).reshape(4,len(t))
                slopes = fit_slopes(signal,t)
                deletion = np.stack([fit_slopes(signal[:,p],t[p]) for p in keep_quarter])
        features[key] = {"slopes":slopes,"deletion":deletion,"rings":rings}
    flags,clusters = evaluate(features,*BANDS)
    cells = []
    area_by_ps = {}
    count = Counter()
    ps_count = Counter()
    reasons = Counter()
    for key, info in features.items():
        category, observation, reason = flags[key]
        name = area_name(key)
        group = members[key]
        for i in group:
            area_by_ps[int(ids[i])] = (name,category,observation)
        count[category]+=1
        ps_count[category]+=len(group)
        reasons[reason]+=1
        x,y = key
        def ll(a,b):
            return [round(ORIGIN_LON+a*CELL_M/X_FACTOR,8),round(ORIGIN_LAT+b*CELL_M/METERS_PER_DEG,8)]
        outline = [ll(x,y),ll(x+1,y),ll(x+1,y+1),ll(x,y+1),ll(x,y)]
        rep = int(ids[min(group,key=lambda k:float(np.linalg.norm(xy[k]-(np.asarray(key)+.5)*CELL_M)))])
        vals = info["slopes"]
        properties = {
            "area_id":name,"priority":category,"observation":observation,"reason":reason,
            "ps_total":len(group),"ps_shared":len(paired.get(key,[])),
            "ring_cells":info["rings"],"representative_ps":rep,
            "cluster":clusters.get(key),
            "slopes_mm_year":None if vals is None else np.round(vals,3).tolist(),
        }
        cells.append({"type":"Feature","properties":properties,"geometry":{"type":"Polygon","coordinates":[outline]}})
    alternatives = []
    for low,high in [(4,8),BANDS,(6,12)]:
        alt, comp = evaluate(features,low,high)
        a = Counter(val[0] for val in alt.values())
        p = Counter()
        for key, val in alt.items():
            p[val[0]]+=len(members[key])
        alternatives.append({
            "bands_mm_year":[low,high],"areas":{k:a[k] for k in CLASSES},"points":{k:p[k] for k in CLASSES},
            "survey_clusters":len(set(comp.values())),
            "changed_areas":sum(alt[k][0]!=flags[k][0] for k in flags),
            "base_survey_retained":sum(k in comp for k in clusters),
        })
    examples={}
    for cls in CLASSES:
        rows=[r["properties"] for r in cells if r["properties"]["priority"]==cls]
        ordered=sorted(rows,key=lambda r:(-r["ps_shared"], r["area_id"]))
        if ordered:
            examples[cls]=ordered[0]
    summary = {
        "definition":"Приоритет полевого обследования по воспроизводимому локальному контрасту LOS.",
        "grid":{"size_m":CELL_M,"origin_degrees":[ORIGIN_LON,ORIGIN_LAT],"projection":"local_equirectangular"},
        "min_shared_ps":MIN_PS,"min_ring_cells_each":MIN_RING_CELLS,"rings_m":RINGS,
        "bands_mm_year":BANDS,"approval_basis":"operational_thresholds_not_calibrated_to_gnss",
        "slope_order":["all_ps_ring_1","mask_ring_1","all_ps_ring_2","mask_ring_2"],
        "survey_clusters":len(set(clusters.values())),
        "scope":"counts describe occupied screening cells and PS inside them",
        "reason_counts_areas":dict(reasons),"exposure_known":False,
        "categories":[{"key":k,"label":label,"color":color,"areas":count[k],"points":ps_count[k]}
                      for k,(label,color) in CLASSES.items()],
        "observations":[{"key":k,"label":label,"color":color,"areas":sum(v[1]==k for v in flags.values())}
                        for k,(label,color) in SUPPORT.items()],
        "threshold_sensitivity":alternatives,"examples":examples,
    }
    return summary,{"type":"FeatureCollection","features":cells},area_by_ps
