(() => {
  const $ = id => document.getElementById(id);
  const normalize = value => value.normalize("NFKC").toLowerCase();
  const nodes = new Map();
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
  for (const edge of $("relations").querySelectorAll(".relation")) {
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
    }
    for (const item of linked.filter(n => n.week)) {
      node.weeks.add(item.week);
      for (const topic of topics) {
        item.topics.add(topic.id);
        topic.weeks.add(item.week);
      }
    }
  }

  const fields = ["query", "kind", "week", "topic"];
  const initial = {id: "", query: "", kind: "", week: "", topic: "", limit: 24, neighbors: 4, zoom: 1, x: 0, y: 0};
  let state;
  const canvas = $("map-canvas");
  const types = new Map([...$("kind").options].map(o => [o.value, o.text]));
  function save(push = false) {
    const hash = state.id ? "#node-" + encodeURIComponent(state.id) : "#directory";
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
  function select(id) {
    if (id !== state.id) {
      save();
      if (!results().some(n => n.id === id)) state.query = $("query").value = "";
      state.id = id;
      resetView();
      save(true);
    }
    render();
    $("selected-title").focus({preventScroll: true});
  }
  function transform() {
    $("world").style.transform = `translate(${state.x}px, ${state.y}px) scale(${state.zoom})`;
    $("recenter").textContent = Math.round(state.zoom * 100) + "%";
  }
  function draw() {
    const node = nodes.get(state.id);
    $("edges").replaceChildren();
    $("vertices").replaceChildren();
    $("evidence").replaceChildren();
    $("expand").hidden = true;
    $("read").hidden = !node?.href;
    $("meta").textContent = node?.row.querySelector("small").textContent || "";
    $("selected-title").textContent = node?.label || "일치하는 자료가 없습니다.";
    $("description").textContent = node?.summary || "";
    $("relation-count").textContent = "";
    transform();
    if (!node) return;
    if (node.href) $("read").setAttribute("href", node.href);

    const nearby = [...node.neighbors.keys()].map(id => nodes.get(id)).filter(matchesFilters);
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
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.setAttribute("x1", center.x);
        line.setAttribute("y1", center.y + i * 7);
        line.setAttribute("x2", x);
        line.setAttribute("y2", y + i * 7);
        line.setAttribute("class", status);
        $("edges").append(line);
      });
      vertex(neighbor, x, y);
      for (const edge of edges) {
        const detail = edge.cloneNode(true);
        const link = document.createElement("button");
        link.textContent = neighbor.label + " 탐색";
        link.onclick = () => neighbor.button.click();
        detail.append(link);
        $("evidence").append(detail);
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
      n.button.setAttribute("aria-current", String(n.id === state.id));
    }
    $("count").textContent = `검색 결과 ${matches.length}건`;
    $("more").hidden = matches.length <= state.limit;
    draw();
  }
  function restore() {
    const saved = history.state;
    state = {...initial, ...saved?.map};
    let fragment = "";
    try { fragment = decodeURIComponent(location.hash.slice(1)); } catch { /* Invalid deep link. */ }
    if (fragment.startsWith("node-") && nodes.has(fragment.slice(5))) state.id = fragment.slice(5);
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
  $("filters").addEventListener("input", filter);
  $("filters").addEventListener("reset", () => setTimeout(filter, 0));
  $("more").onclick = () => { state.limit += initial.limit; render(); save(); };
  $("expand").onclick = () => { state.neighbors += initial.neighbors; draw(); save(); };

  function zoom(factor) {
    const next = Math.max(.4, Math.min(3, state.zoom * factor));
    const ratio = next / state.zoom;
    state.x = canvas.clientWidth / 2 * (1 - ratio) + state.x * ratio;
    state.y = canvas.clientHeight / 2 * (1 - ratio) + state.y * ratio;
    state.zoom = next;
    transform();
    save();
  }
  $("zoom-in").onclick = () => zoom(1.25);
  $("zoom-out").onclick = () => zoom(.8);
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
  new ResizeObserver(draw).observe(canvas);
})();
