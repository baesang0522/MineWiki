(() => {
  const $ = id => document.getElementById(id);
  const normalize = value => value.normalize("NFKC").toLowerCase();
  const nodes = new Map();
  const redirects = new Map();
  for (const link of document.querySelectorAll("[data-redirect]")) {
    redirects.set(link.id.slice(5), link.dataset.redirect);
    link.remove();
  }
  const resolve = id => redirects.get(id) || id;
  for (const row of $("records").children) {
    const id = row.id.slice(5);
    const name = row.querySelector(".record-name");
    const label = name.textContent;
    const {kind, week, aliases, summary} = row.dataset;
    const button = document.createElement("button");
    button.textContent = label;
    button.addEventListener("click", () => {
      select(id);
      $("explorer").scrollIntoView({block: "start"});
    });
    nodes.set(id, {
      id, row, button, label, kind, week, summary, href: name.getAttribute("href"),
      text: normalize([id, label, week, aliases, summary].join(" ")),
      neighbors: new Map(), topics: new Set(), weeks: new Set(week ? [week] : [])
    });
    name.replaceWith(button);
    // Static links target the list. Enhanced deep links open the graph at the top.
    row.removeAttribute("id");
  }
  const relations = [...$("relations").querySelectorAll(".relation")];
  for (const edge of relations) {
    const {source, target} = edge.dataset;
    for (const [from, to] of [[source, target], [target, source]]) {
      const neighbors = nodes.get(from).neighbors;
      if (!neighbors.has(to)) neighbors.set(to, []);
      neighbors.get(to).push(edge);
    }
  }
  $("relations").remove();
  // A paper or news item inherits the tags of its directly connected concepts.
  for (const node of nodes.values()) {
    if (node.kind !== "concept") continue;
    const linked = [...node.neighbors.keys()].map(id => nodes.get(id));
    const topics = linked.filter(n => n.kind === "topic");
    for (const topic of topics) {
      node.topics.add(topic.id);
      topic.topics.add(topic.id);
      node.text += " " + topic.text;
    }
    for (const item of linked.filter(n => n.week)) {
      node.weeks.add(item.week);
      for (const topic of topics) {
        item.topics.add(topic.id);
        item.text += " " + topic.text;
        topic.weeks.add(item.week);
      }
    }
  }

  const fields = ["query", "kind", "week", "topic"];
  const initial = {overview: true, id: "", from: "", query: "", kind: "", week: "", topic: "", limit: 24, neighbors: 4, zoom: 1, x: 0, y: 0};
  let state;
  const canvas = $("map-canvas");
  const types = new Map([...$("kind").options].map(o => [o.value, o.text]));
  function save(push = false) {
    const hash = state.overview ? "#graph" : state.id ? "#node-" + encodeURIComponent(state.id) : "#directory";
    history[push ? "pushState" : "replaceState"]({map: {...state}, listTop: $("records").scrollTop}, "", hash);
  }
  function matchesFilters(n) {
    return (!state.kind || state.kind === n.kind) &&
      (!state.week || n.weeks.has(state.week)) && (!state.topic || n.topics.has(state.topic));
  }
  function results() {
    const terms = normalize(state.query.trim()).split(/\s+/);
    return [...nodes.values()].filter(n => matchesFilters(n) && terms.every(term => n.text.includes(term)));
  }
  function resetView() {
    Object.assign(state, {neighbors: initial.neighbors, x: 0, y: 0, zoom: 1});
  }
  function select(id, overview = false) {
    if (id !== state.id || overview !== state.overview) {
      save();
      if (id && !results().some(n => n.id === id)) state.query = $("query").value = "";
      if (id && !matchesFilters(nodes.get(id))) {
        for (const field of ["kind", "topic", "week"]) state[field] = $(field).value = "";
      }
      if (id !== state.id) state.from = state.id;
      state.id = id;
      state.overview = overview;
      resetView();
      save(true);
    }
    render();
    (overview ? canvas : $("selected-title")).focus({preventScroll: true});
  }
  function transform() {
    $("world").style.transform = `translate(${state.x}px, ${state.y}px) scale(${state.zoom})`;
    $("world").style.setProperty("--inverse", 1 / state.zoom);
    $("recenter").textContent = Math.round(state.zoom * 100) + "%";
  }
  function connect(a, b, status) {
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("x1", a.x);
    line.setAttribute("y1", a.y);
    line.setAttribute("x2", b.x);
    line.setAttribute("y2", b.y);
    line.setAttribute("class", status);
    $("edges").append(line);
    return line;
  }

  // Stable starting positions keep disconnected groups on the map without adding links.
  function layout(matches) {
    const points = matches.map((node, i) => ({
      node, x: Math.sqrt(i) * Math.cos(i * 2.4), y: Math.sqrt(i) * Math.sin(i * 2.4),
      lines: [], dx: 0, dy: 0
    }));
    const byId = new Map(points.map(p => [p.node.id, p]));
    const links = [];
    for (const {dataset} of relations) {
      const a = byId.get(dataset.source), b = byId.get(dataset.target);
      if (a && b) links.push({a, b, status: dataset.status});
    }
    // Repel close pairs, pull linked nodes together and gradually settle the layout.
    const steps = 240;
    for (let step = 0; step < steps; step++) {
      for (const p of points) {
        p.dx = -p.x * .012;
        p.dy = -p.y * .012;
      }
      for (let i = 0; i < points.length; i++) {
        const a = points[i];
        for (let j = 0; j < i; j++) {
          const b = points[j], x = a.x - b.x, y = a.y - b.y;
          const distance = .01 + x * x + y * y;
          if (distance > 18) continue;
          const force = 3 / distance - 3 / 18;
          a.dx += x * force;
          a.dy += y * force;
          b.dx -= x * force;
          b.dy -= y * force;
        }
      }
      for (const {a, b} of links) {
        const x = (a.x - b.x) * .4, y = (a.y - b.y) * .4;
        a.dx -= x;
        a.dy -= y;
        b.dx += x;
        b.dy += y;
      }
      for (const p of points) {
        const move = Math.min(.22, (1 - step / steps) * 2 / (Math.hypot(p.dx, p.dy) || 1));
        p.x += p.dx * move;
        p.y += p.dy * move;
      }
    }
    for (const axis of ["x", "y"]) {
      const values = points.map(p => p[axis]);
      const low = Math.min(...values), high = Math.max(...values);
      for (const p of points) p[axis] = high === low ? .5 : (p[axis] - low) / (high - low);
    }
    return {points, links};
  }

  let network;
  function drawOverview(matches) {
    if (!network || network.points.length !== matches.length ||
        network.points.some((p, i) => p.node !== matches[i])) network = layout(matches);
    const {points, links} = network;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    $("totals").textContent = `자료 ${points.length}개 · 연결 ${links.length}개`;
    for (const p of points) {
      p.position = {x: 24 + p.x * (width - 48), y: 24 + p.y * (height - 48)};
      p.lines = [];
    }
    // Keep the centers separately selectable even on narrow screens.
    const gap = width < 500 ? 13 : 18;
    for (let pass = 0; pass < 10; pass++) {
      for (let i = 0; i < points.length; i++) {
        const a = points[i].position;
        for (let j = 0; j < i; j++) {
          const b = points[j].position, x = a.x - b.x, y = a.y - b.y;
          if (x * x + y * y >= gap * gap) continue;
          const shift = (gap / (Math.hypot(x, y) || 1) - 1) / 2;
          a.x += x * shift;
          a.y += y * shift;
          b.x -= x * shift;
          b.y -= y * shift;
        }
      }
    }
    for (const {a, b, status} of links) {
      const line = connect(a.position, b.position, status);
      a.lines.push(line);
      b.lines.push(line);
    }
    const labels = [];
    for (const p of [...points].sort((a, b) => b.lines.length - a.lines.length)) {
      const {node, position: {x, y}} = p;
      const dot = document.createElement("button");
      dot.className = "dot";
      dot.dataset.kind = node.kind;
      dot.dataset.node = node.id;
      dot.setAttribute("aria-label", types.get(node.kind) + " · " + node.label);
      dot.style.left = x + "px";
      dot.style.top = y + "px";
      const diameter = width < 500 ? Math.min(14, 5 + p.lines.length) : Math.min(20, 8 + p.lines.length);
      dot.style.setProperty("--diameter", diameter + "px");
      const label = document.createElement("span");
      label.textContent = node.label;
      dot.append(label);
      if (((node.kind === "topic" && p.lines.length >= 4) || points.length <= 16) &&
          labels.every(pos => Math.abs(pos.x - x) > 120 || Math.abs(pos.y - y) > 32)) {
        dot.classList.add("labelled");
        labels.push({x, y});
      }
      function highlight(active) {
        for (const line of p.lines) line.classList.toggle("highlight", active);
        label.style.translate = "";
        if (!active) return;
        const bounds = canvas.getBoundingClientRect();
        const box = label.getBoundingClientRect();
        const dx = Math.max(0, bounds.left + 4 - box.left) - Math.max(0, box.right - bounds.right + 4);
        const dy = box.bottom > bounds.bottom ? -box.height - dot.offsetHeight - 12 : 0;
        label.style.translate = `${dx}px ${dy}px`;
      }
      dot.onpointerenter = dot.onfocus = () => highlight(true);
      dot.onpointerleave = dot.onblur = () => highlight(false);
      dot.onclick = () => select(node.id);
      $("vertices").append(dot);
    }
  }
  function draw(matches = results()) {
    const node = nodes.get(state.id);
    canvas.classList.toggle("overview", state.overview);
    $("overview").setAttribute("aria-pressed", String(state.overview));
    $("nearby").setAttribute("aria-pressed", String(!state.overview));
    $("nearby").disabled = !node;
    $("overview-key").hidden = !state.overview;
    $("panel").hidden = state.overview;
    $("empty").hidden = !!matches.length;
    $("edges").replaceChildren();
    $("vertices").replaceChildren();
    $("evidence").replaceChildren();
    $("lesson").replaceChildren();
    $("expand").hidden = true;
    transform();
    if (state.overview) return drawOverview(matches);
    $("read").hidden = !node?.href;
    $("meta").textContent = node?.row.querySelector("small").textContent || "";
    $("selected-title").textContent = node?.label || "일치하는 자료가 없습니다.";
    $("description").textContent = node?.summary || "";
    $("relation-count").textContent = "";
    if (!node) return;
    if (node.href) $("read").setAttribute("href", node.href);
    const lesson = node.row.querySelector("template");
    if (lesson) $("lesson").append(lesson.content.cloneNode(true));

    const linked = [...node.neighbors.keys()].map(id => nodes.get(id));
    const topics = linked.filter(n => n.kind === "topic");
    if (topics.length) {
      const links = document.createElement("div");
      links.className = "topic-links";
      links.append(lesson ? "관련 주제" : "주제");
      for (const topic of topics) {
        const button = document.createElement("button");
        button.textContent = topic.label;
        button.onclick = () => select(topic.id);
        links.append(button);
      }
      if (lesson) $("lesson").querySelector("h3").before(links);
      else $("lesson").append(links);
    }
    const nearby = linked.filter(matchesFilters);
    nearby.sort((a, b) => Number(b.id === state.from) - Number(a.id === state.from));
    const visible = nearby.slice(0, state.neighbors);
    const width = canvas.clientWidth, height = canvas.clientHeight;
    const center = {x: width / 2, y: height / 2};
    function vertex(n, x, y) {
      const button = document.createElement("button");
      button.className = "vertex";
      button.dataset.kind = n.kind;
      button.dataset.node = n.id;
      button.setAttribute("aria-current", String(n === node));
      button.title = n.label;
      button.style.left = x + "px";
      button.style.top = y + "px";
      const kind = document.createElement("small"), label = document.createElement("span");
      kind.textContent = types.get(n.kind);
      label.textContent = n.label;
      button.append(kind, label);
      button.addEventListener("click", () => select(n.id));
      $("vertices").append(button);
    }
    vertex(node, center.x, center.y);
    visible.forEach((neighbor, index) => {
      const x = width * (index % 2 ? .845 : .155);
      const rows = Math.ceil(visible.length / 2);
      const step = Math.max(76, (height - 92) / Math.max(1, rows - 1));
      const y = rows === 1 ? center.y : 46 + Math.floor(index / 2) * step;
      const edges = node.neighbors.get(neighbor.id);
      const statuses = [...new Set(edges.map(edge => edge.dataset.status))];
      statuses.forEach((status, i) => {
        connect({x: center.x, y: center.y + i * 7}, {x, y: y + i * 7}, status);
      });
      vertex(neighbor, x, y);
      for (const edge of edges) {
        const detail = edge.cloneNode(true);
        if (lesson && index === 0) {
          detail.open = true;
          $("lesson").querySelector("h3").before(detail);
        }
        const link = document.createElement("button");
        link.textContent = neighbor.label + " 탐색";
        link.onclick = () => neighbor.button.click();
        detail.append(link);
        if (!detail.open) $("evidence").append(detail);
      }
    });
    $("relation-count").textContent = `연결 자료 ${visible.length} / ${nearby.length}건`;
    $("expand").hidden = visible.length >= nearby.length;
  }
  function render(matches = results()) {
    for (const n of nodes.values()) n.row.hidden = true;
    const page = matches.slice(0, state.limit);
    const selected = nodes.get(state.id);
    if (selected && !page.includes(selected) && matches.includes(selected)) page[page.length - 1] = selected;
    for (const n of page) {
      n.row.hidden = false;
      n.button.setAttribute("aria-current", String(!state.overview && n.id === state.id));
    }
    $("count").textContent = `검색 결과 ${matches.length}건`;
    $("more").hidden = matches.length <= state.limit;
    draw(matches);
  }
  function restore() {
    const saved = history.state;
    state = {...initial, ...saved?.map};
    let fragment = "";
    try { fragment = decodeURIComponent(location.hash.slice(1)); } catch { /* Invalid deep link. */ }
    state.topic = resolve(state.topic);
    if (fragment.startsWith("node-") && nodes.has(resolve(fragment.slice(5)))) {
      state.id = resolve(fragment.slice(5));
      state.overview = false;
    }
    for (const field of fields) {
      $(field).value = state[field];
      state[field] = $(field).value;
    }
    const matches = results();
    if (!nodes.has(state.id)) {
      state.id = (matches.find(n => n.kind === "paper" && n.neighbors.size) || matches[0])?.id || "";
    }
    render(matches);
    $("records").scrollTop = saved?.listTop || 0;
    save();
  }
  function filter() {
    for (const field of fields) state[field] = $(field).value;
    state.limit = initial.limit;
    $("records").scrollTop = 0;
    resetView();
    const matches = results();
    if (!matches.some(n => n.id === state.id)) state.id = matches[0]?.id || "";
    render(matches);
    save();
  }
  $("filters").addEventListener("submit", event => event.preventDefault());
  $("overview").onclick = () => select(state.id, true);
  $("nearby").onclick = () => select(state.id);
  $("filters").addEventListener("input", filter);
  $("filters").addEventListener("reset", () => setTimeout(filter, 0));
  $("more").onclick = () => { state.limit += initial.limit; render(); save(); };
  $("expand").onclick = () => { state.neighbors += initial.neighbors; draw(); save(); };

  function zoom(factor, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
    const next = Math.max(.4, Math.min(state.overview ? 8 : 3, state.zoom * factor));
    const ratio = next / state.zoom;
    state.x = x * (1 - ratio) + state.x * ratio;
    state.y = y * (1 - ratio) + state.y * ratio;
    state.zoom = next;
    transform();
    save();
  }
  $("zoom-in").onclick = () => zoom(1.25);
  $("zoom-out").onclick = () => zoom(.8);
  canvas.addEventListener("wheel", event => {
    if (!state.overview || event.ctrlKey) return;
    event.preventDefault();
    const bounds = canvas.getBoundingClientRect();
    zoom(Math.exp(-event.deltaY * .002), event.clientX - bounds.left, event.clientY - bounds.top);
  }, {passive: false});
  $("recenter").onclick = () => { Object.assign(state, {zoom: 1, x: 0, y: 0}); transform(); save(); };
  canvas.addEventListener("keydown", event => {
    const offset = {ArrowLeft: [40, 0], ArrowRight: [-40, 0], ArrowUp: [0, 40], ArrowDown: [0, -40]}[event.key];
    if (!offset) return;
    event.preventDefault();
    state.x += offset[0]; state.y += offset[1];
    transform();
    save();
  });
  let drag;
  canvas.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0 || event.target.closest("button")) return;
    event.preventDefault();
    canvas.focus({preventScroll: true});
    drag = {id: event.pointerId, x: event.clientX - state.x, y: event.clientY - state.y};
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", event => {
    if (drag?.id !== event.pointerId) return;
    state.x = event.clientX - drag.x; state.y = event.clientY - drag.y;
    transform();
  });
  function endDrag(event) {
    if (drag?.id !== event.pointerId) return;
    drag = null;
    save();
  }
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("lostpointercapture", endDrag);
  $("read").addEventListener("click", () => save());
  $("records").addEventListener("scrollend", () => save());
  window.addEventListener("pagehide", () => save());
  window.addEventListener("popstate", restore);
  $("filters").hidden = $("explorer").hidden = false;
  restore();
  new ResizeObserver(() => draw()).observe(canvas);
})();
