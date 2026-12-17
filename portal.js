(() => {
  "use strict";

  const find = (id) => document.getElementById(id);
  const status = find("load-status");
  const payload = window.STAMPS_PORTAL_DATA;
  if (!window.L || payload?.metadata?.schema_version !== 3 || !payload.points?.length) {
    status.textContent = "Не удалось загрузить карту или набор точек. Попробуйте обновить страницу.";
    return;
  }

  const { metadata, points, columns } = payload;
  const dates = metadata.date_labels;
  const index = Object.fromEntries(columns.map((key, i) => [key, i]));
  const number = (value, digits = 1) => Number.isFinite(value)
    ? value.toLocaleString("ru-RU", { maximumFractionDigits: digits }) : "Нет данных";
  const date = (iso) => iso.split("-").reverse().join(".");
  const svgNamespace = "http://www.w3.org/2000/svg";
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const svgNode = (tag, attrs, text) => {
    const el = document.createElementNS(svgNamespace, tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const priorities = metadata.inspection_priority;
  const priorityClass = Object.fromEntries(priorities.categories.map((x) => [x.key,x]));
  const supportClass = Object.fromEntries(priorities.observations.map((x) => [x.key,x]));
  const areasById = new Map(payload.areas.features.map((item) => [item.properties.area_id, item.properties]));
  const reasonText = {
    coverage: "Покрытия общими PS или опорными ячейками недостаточно.",
    reference_or_mask: "Оценка меняет знак выраженного сигнала или пересекает порог при смене опоры или маски.",
    weak: "Во всех четырёх вариантах модуль локальной оценки ниже 5 мм/год.",
    moderate: "Одинаковый знак, модуль 5–10 мм/год в каждом варианте.",
    isolated: "Выраженный контраст без соседней ячейки того же знака.",
    epoch_sensitivity: "Выраженный контраст чувствителен к исключению блока дат.",
    repeatable: "Выраженный контраст повторяется в соседних ячейках и устойчив к исключению блока дат.",
  };
  const layerConfig = {
    priority: {
      title: "Приоритет обследования · ячейки 250 м", areas: "priority",
      note: "Приоритет основан на повторяемости локального LOS по опорам, маске и соседним ячейкам. Серый обозначает неопределённость.",
    },
    observation: {
      title: "Надёжность оценки по участкам", areas: "observation",
      note: "Отдельно показано, где варианты согласуются, где меняются знак выраженной оценки или класс и где мало наблюдений.",
    },
    gamma: {
      title: "Согласованность фаз γ", min: 0.3, max: 1, digits: 2,
      colors: ["#e2eff5", "#79a8c4", "#214e79"], key: "gamma",
      note: "Показатель отбора PS по серии. γ не даёт неопределённость смещения отдельной точки.",
    },
    velocity: {
      title: "Относительная скорость LOS, мм/год", min: -20, max: 20,
      colors: ["#62387e", "#eee9f0", "#007471"], key: "velocity_los_mm_year",
      note: "Линейная оценка LOS относительно среднего по сцене. Края шкалы включают значения за её пределами.",
    },
    last: {
      title: "LOS к последней дате, мм", min: -60, max: 60,
      colors: ["#62387e", "#eee9f0", "#007471"], key: "last_los_mm",
      note: "Разность между последней съёмкой и нулевой датой ряда. Края шкалы включают значения за её пределами.",
    },
    sensitivity: {
      title: "Чувствительность к маске PS, мм", min: 0, max: 35,
      colors: ["#eee8f5", "#af86ba", "#664288"], key: "mask_sensitivity_rms_mm",
      note: "СКО разности рядов на всех датах в общей опоре. Светло-серые точки исключены из сравнения. Край шкалы включает значения выше 35 мм.",
    },
    mask: {
      title: "Участие в опыте γ ≥ 0,55",
      note: "Фиолетовые точки вошли в диагностический опыт. Цвет обозначает участие в расчёте.",
    },
  };

  const bounds = L.latLngBounds(points.map((row) => [row[index.latitude_deg], row[index.longitude_deg]]));
  const map = L.map("map", { preferCanvas: true, zoomControl: true, scrollWheelZoom: false });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "© <a href=\"https://www.openstreetmap.org/copyright\">Участники OpenStreetMap</a>",
    maxZoom: 19,
  }).addTo(map);
  const fitScene = () => map.fitBounds(bounds, { padding: [18, 18] });
  fitScene();

  const renderer = L.canvas({ padding: 0.3, tolerance: 5 });
  const markers = new Map();
  const pointLayer = L.layerGroup();
  let selected = null;
  let highlight;
  const noData = "#aab8c0";
  const included = "#6a4488";
  function gradient(color, config) {
    const span = Math.min(1, Math.max(0, (color - config.min) / (config.max - config.min))) * 2;
    const start = Math.min(1, Math.floor(span));
    const ratio = span - start;
    const hex = (string, slot) => parseInt(string.slice(1 + slot * 2, 3 + slot * 2), 16);
    const parts = [0, 1, 2].map(
      (k) => Math.round(hex(config.colors[start], k) * (1 - ratio) + hex(config.colors[start + 1], k) * ratio),
    );
    return "rgb(" + parts.join(",") + ")";
  }

  function colorFor(row) {
    const key = find("layer").value;
    if (key === "mask") return row[index.mask_series_mm] === null ? noData : included;
    const config = layerConfig[key];
    const value = row[index[config.key]];
    return Number.isFinite(value) ? gradient(value, config) : noData;
  }

  function updateLegend() {
    const config = layerConfig[find("layer").value];
    find("legend-title").textContent = config.title;
    find("layer-note").textContent = config.note;
    const gradientBar = find("legend-bar");
    const ticks = find("legend-ticks");
    const classes = find("legend-classes");
    classes.replaceChildren();
    ticks.replaceChildren();
    gradientBar.hidden = !config.colors;
    if (config.colors) {
      gradientBar.style.background = "linear-gradient(90deg," + config.colors.join(",") + ")";
      for (const v of [config.min, (config.min + config.max) / 2, config.max]) {
        ticks.append(node("span", number(v, config.digits)));
      }
    }
    const categories = config.areas === "priority" ? priorities.categories : priorities.observations;
    const entries = config.areas
      ? categories.map((entry) => [entry.color, entry.label + " (" + number(entry.areas,0) + ")"])
      : config.colors ? [[noData, "Нет значения"]] : [[included, "В опыте"], [noData, "Вне маски"]];
    for (const [color, description] of entries) {
      const item = node("li");
      const swatch = node("span", undefined, "swatch");
      swatch.style.background = color;
      item.append(swatch, node("span", description));
      classes.append(item);
    }
  }

  function appendEntry(dl, label, value) {
    const item = node("div");
    item.append(node("dt", label), node("dd", value));
    dl.append(item);
  }

  function plotSeries(row, paired) {
    const baseline = row[index.scene_series_mm];
    const offset = metadata.sensitivity_reference.base_scene_offset_mm;
    const first = paired ? baseline.map((v, i) => Number.isFinite(v) ? v - offset[i] : null) : baseline;
    const curves = [
      { values: first, color: "#006760", label: paired ? "Все PS, общая опора" : "Исправленный ряд LOS" },
    ];
    if (paired) curves.push({ values: row[index.mask_series_mm], color: "#70458a", label: "Маска γ ≥ 0,55" });
    const values = curves.flatMap((curve) => curve.values).filter(Number.isFinite);
    const figure = find("plot");
    figure.replaceChildren();
    if (!values.length) {
      figure.append(node("p", "Нет данных для временного ряда."));
      return;
    }
    const bound = Math.max(10, Math.ceil(Math.max(...values.map(Math.abs)) / 10) * 10);
    const x = (i) => 43 + (i / (dates.length - 1)) * 247;
    const y = (v) => 12 + (bound - v) / (2 * bound) * 118;
    const svg = svgNode("svg", { viewBox: "0 0 302 158", role: "img", "aria-label": "Относительные значения LOS по датам, мм" });
    for (const v of [bound, 0, -bound]) {
      svg.append(svgNode("line", { x1: 43, x2: 290, y1: y(v), y2: y(v), stroke: "#b9c9d3", "stroke-dasharray": "3 3" }),
        svgNode("text", { x: 38, y: y(v) + 4, "text-anchor": "end", fill: "#334b58", "font-size": 10 }, number(v)));
    }
    const positions = [0, dates.indexOf(metadata.temporal_zero), dates.length - 1];
    for (const [j, i] of positions.entries()) {
      svg.append(svgNode("text", { x: x(i), y: 149, "text-anchor": ["start", "middle", "end"][j], fill: "#334b58", "font-size": 10 }, date(dates[i])));
    }
    for (const { values: series, color, label } of curves) {
      let previous = false;
      const d = series.map((v,i) => {
        if (!Number.isFinite(v)) {
          previous = false;
          return "";
        }
        const segment = (previous ? "L" : "M") + x(i).toFixed(2) + "," + y(v).toFixed(2);
        previous = true;
        return segment;
      }).join(" ");
      svg.append(svgNode("path", { d, fill: "none", stroke: color, "stroke-width": 1.7 }));
      series.forEach((v, i) => {
        if (Number.isFinite(v)) svg.append(svgNode("circle", { cx: x(i), cy: y(v), fill: color, r: 1.9 }));
      });
      const desc = node("span", label);
      desc.style.color = color;
      figure.append(desc, node("br"));
    }
    figure.prepend(svg);
    find("series-caption").textContent = paired
      ? "LOS, мм. Обе кривые приведены к среднему одинаковых PS на каждой дате."
      : "LOS, мм, относительно среднего всей сцены. Устойчивость опоры не подтверждена.";
  }

  function showArea(area, hasMask) {
    const section = find("area-detail");
    section.replaceChildren();
    section.hidden = !area;
    if (!area) return;
    section.append(node("strong", area.area_id + " · " + priorityClass[area.priority].label));
    section.append(node("p", reasonText[area.reason]));
    section.append(node("p", supportClass[area.observation].label + ". " +
      area.ps_shared + " из " + area.ps_total + " PS сравнимы в обоих вариантах."));
    if (area.slopes_mm_year) {
      const values = area.slopes_mm_year;
      section.append(node("p", "Локальный LOS, мм/год: " +
        number(Math.min(...values),2) + " … " + number(Math.max(...values),2) + "."));
    }
    if (!hasMask) section.append(node("p", "Этот PS вне сравнимого набора. Приоритет относится к ячейке."));
  }

  function selectPoint(row, fly) {
    selected = row;
    const id = row[index.ps_id];
    find("point-title").textContent = "Отражатель PS " + id;
    find("point-status").textContent = id === metadata.external_check.ps_id
      ? "Ближайший PS к NURG. Независимое подтверждение его смещения отсутствует."
      : "Диагностический ряд в относительной опоре.";
    find("point-stats").replaceChildren();
    appendEntry(find("point-stats"), "γ", number(row[index.gamma], 3));
    appendEntry(find("point-stats"), "Скорость LOS, мм/год", number(row[index.velocity_los_mm_year], 2));
    appendEntry(find("point-stats"), "Последний LOS, мм", number(row[index.last_los_mm]));
    appendEntry(find("point-stats"), "Чувствительность к маске, мм", number(row[index.mask_sensitivity_rms_mm]));
    find("ps-id").value = id;
    find("search-status").textContent = "";
    find("series-panel").hidden = false;
    showArea(areasById.get(row[index.priority_area_id]), row[index.mask_series_mm] !== null);
    const compare = find("compare-mask");
    compare.disabled = row[index.mask_series_mm] === null;
    if (compare.disabled) compare.checked = false;
    plotSeries(row, compare.checked);
    const location = [row[index.latitude_deg], row[index.longitude_deg]];
    if (highlight) highlight.remove();
    highlight = L.circleMarker(location, { radius: 8, weight: 2, color: "#172c3e", fill: false, interactive: false }).addTo(map);
    if (fly) map.setView(location, Math.max(map.getZoom(), 13));
  }

  for (const row of points) {
    const fillColor = noData;
    const marker = L.circleMarker([row[index.latitude_deg], row[index.longitude_deg]],
      { renderer, radius: 3.4, weight: 0, fillColor, fillOpacity: 0.86 });
    marker.on("click", () => selectPoint(row, false)).addTo(pointLayer);
    markers.set(row[index.ps_id], marker);
  }

  function areaStyle(feature) {
    const item = feature.properties;
    const support = find("layer").value === "observation";
    const paint = support ? supportClass[item.observation] : priorityClass[item.priority];
    const emphasis = !support && (item.priority === "survey" || item.priority === "watch");
    return { renderer, color: emphasis ? "#593842" : "#f5f8f9", weight: emphasis ? 1.25 : .25,
      fillColor: paint.color, fillOpacity: emphasis ? 1 : .82 };
  }
  const areaLayer = L.geoJSON(payload.areas, {
    style: areaStyle,
    onEachFeature(feature, layer) {
      layer.on("click", () => selectPoint(lookup.get(feature.properties.representative_ps), false));
    },
  });

  const prioritiesOverlay = L.layerGroup();
  for (const item of payload.areas.features) {
    const area = item.properties;
    if (area.priority !== "watch" && area.priority !== "survey") continue;
    const vertices = item.geometry.coordinates[0];
    const middle = [(vertices[0][1]+vertices[2][1])/2, (vertices[0][0]+vertices[2][0])/2];
    const mark = L.circleMarker(middle,{renderer,radius:4,weight:1,color:"#593842",
      fillColor:priorityClass[area.priority].color,fillOpacity:.98});
    mark.on("click",() => selectPoint(lookup.get(area.representative_ps),false));
    mark.addTo(prioritiesOverlay);
  }

  function updateLayer() {
    updateLegend();
    prioritiesOverlay.remove();
    if (layerConfig[find("layer").value].areas) {
      pointLayer.remove();
      areaLayer.setStyle(areaStyle);
      areaLayer.addTo(map);
      if (find("layer").value === "priority") prioritiesOverlay.addTo(map);
    } else {
      areaLayer.remove();
      for (const row of points) markers.get(row[index.ps_id]).setStyle({ fillColor: colorFor(row) });
      pointLayer.addTo(map);
    }
    if (highlight) highlight.bringToFront();
  }
  find("layer").addEventListener("change", updateLayer);
  find("find-point").addEventListener("submit", (event) => {
    event.preventDefault();
    const id = Number(find("ps-id").value);
    const row = lookup.get(id);
    if (row) selectPoint(row, true);
    else find("search-status").textContent = "Такой PS отсутствует в наборе.";
  });
  find("compare-mask").addEventListener("change", (event) => plotSeries(selected, event.target.checked));
  const lookup = new Map(points.map((row) => [row[index.ps_id],row]));
  find("near-nurg").addEventListener("click", () => selectPoint(lookup.get(metadata.external_check.ps_id), true));
  find("fit-scene").addEventListener("click", fitScene);
  for (const id of ["layer","find-button","near-nurg","fit-scene"]) find(id).disabled = false;

  function addTable(container, heads, rows) {
    const wrap = node("div", undefined, "table-scroll");
    const table = node("table");
    const head = node("thead");
    const tr = node("tr");
    for (const label of heads) {
      const th = node("th", label); th.scope = "col"; tr.append(th);
    }
    head.append(tr);
    table.append(head);
    const body = node("tbody");
    for (const row of rows) {
      const line = node("tr");
      for (const value of row) line.append(node("td", value));
      body.append(line);
    }
    table.append(body);
    wrap.append(table);
    container.append(wrap);
  }

  function showPriorities() {
    addTable(find("priority-counts"), ["Приоритет", "Участки", "PS в этих участках"],
      priorities.categories.map((r) => [r.label,number(r.areas,0),number(r.points,0)]));
    addTable(find("priority-sensitivity"),
      ["Пороги","Обслед.","Набл.","Низкий","Неопр.","Смена"],
      priorities.threshold_sensitivity.map((r) => [r.bands_mm_year.join(" / "),
        ...["survey","watch","low","insufficient"].map((key) => number(r.areas[key],0)), number(r.changed_areas,0)]));
    find("priority-sensitivity").append(node("p","Пороги в мм/год. Показано количество ячеек по классам и число смен класса относительно порогов 5/10."));
    const candidates = payload.areas.features.map(f => f.properties).filter(a => a.priority === "watch").slice(0,3);
    const examples = [...candidates.map(area => ["watch",area]),
      ...Object.entries(priorities.examples).filter(([key]) => key !== "watch")];
    for (const [key, area] of examples) {
      const btn = node("button", priorityClass[key].label + " · " + area.area_id);
      btn.type = "button";
      btn.addEventListener("click", () => {
        find("layer").value = "priority";
        updateLayer();
        selectPoint(lookup.get(area.representative_ps), true);
        find("map-panel").scrollIntoView({block:"start"});
      });
      find("priority-examples").append(btn);
    }
  }

  function showEvidence() {
    const closure = find("closure-evidence");
    closure.append(node("h3","Независимые интерферограммы"));
    addTable(closure,
      ["Пара", "PS в полном расчёте ESD", "Медианный остаток, рад", "Нулевые циклы в локальных группах"],
      metadata.closure_check.map((item) => [item.pair, number(item.supported_ps,0), number(item.median_abs_wrapped_rad,3),
        "Все PS: " + item.local_aoi_full_zero + " из " + item.local_aoi_cluster_ps +
        "; маска: " + item.local_aoi_mask_zero + " из " + item.local_aoi_cluster_ps]),
    );
    const values = metadata.closure_check[0].ps_93472_long_edge_coherence;
    closure.append(node("p","Одно длинное ребро у PS 93472 имеет когерентность " + number(Math.min(...values),2) +
      ". Обе проверки исключают эту точку из проверки целых циклов."));
    const gnss = find("gnss-evidence");
    const check = metadata.external_check;
    gnss.append(node("h3","Внешнее сопоставление с ГНСС"));
    gnss.append(node("p", "Две обработки наблюдений станции NURG, " + check.common_count +
      " общих дат, нулевая эпоха сравнения " + date(check.zero_epoch) +
      ". СКО между PRIDE и RTKLIB — " + number(check.pride_rtklib_rmse_mm,2) + " мм LOS."));
    const agreementRows = [["Все PS", "full"],["Маска γ ≥ 0,55","mask"]].map(([label, key]) =>
      [label, ...["PRIDE","RTKLIB"].map((software) => number(check.rmse[key][software].rmse_mm,2)),
        ...["PRIDE","RTKLIB"].map((software) => number(check.rmse[key][software].pearson_r,2))]);
    addTable(gnss, ["Вариант", "СКО к PRIDE, мм", "СКО к RTKLIB, мм","r с PRIDE","r с RTKLIB"], agreementRows);
    if (check.historical) {
      gnss.append(node("p", "До поправки UTC: СКО " + number(check.historical.PRIDE.rmse_mm,2) + " / " +
        number(check.historical.RTKLIB.rmse_mm,2) + " мм, r " + number(check.historical.PRIDE.pearson_r,2) +
        " / " + number(check.historical.RTKLIB.pearson_r,2) + ". Это прежняя обработка, опора — среднее всей сцены."));
    }
    gnss.append(node("p","У маски ниже СКО к ГНСС на этих датах. Это сравнение отражателя с антенной и служит проверкой чувствительности."));
  }

  find("period").textContent = "Sentinel‑1B · IW2 VV · " + date(dates[0]) + " — " + date(dates.at(-1));
  find("ps-count").textContent = number(metadata.point_count,0);
  find("date-count").textContent = dates.length;
  find("master-date").textContent = date(metadata.temporal_zero);
  updateLayer();
  showPriorities();
  showEvidence();
  new ResizeObserver(() => map.invalidateSize({ pan: false })).observe(find("map-panel"));
  status.textContent = "";
})();
