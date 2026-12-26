"use strict";
const $ = id => document.getElementById(id);
const dialog = document.querySelector("dialog");
const names = ["companies", "users", "teams", "memberships", "incidents", "messages", "repositories"];
const state = { table: "users", page: 1, sort: "", direction: "desc", q: "", id: "", schema: false };
let snapshot, pending, debounce, live = true, selected, lastResult, lastTable;

function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function icon(name, cls) {
  const ns = "http://www.w3.org/2000/svg";
  const el = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#i-" + name);
  el.setAttribute("aria-hidden", "true");
  if (cls) el.setAttribute("class", cls);
  el.append(use);
  return el;
}
function button(label, action, cls) {
  const el = element("button", label, cls);
  el.onclick = action;
  return el;
}
function go(table, id = "") {
  dialog.close();
  const hash = "#" + table + (id ? "/" + id : "");
  if (location.hash === hash) navigate();
  else location.hash = hash;
}
function navigate() {
  const [name, id] = location.hash.slice(1).split("/");
  state.table = names.includes(name) ? name : "users";
  state.id = state.table !== "memberships" && /^[1-9][0-9]{0,9}$/.test(id) && Number(id)<=2147483647 ? id : "";
  Object.assign(state, {q:"", page:1, sort:"", direction:"desc", schema:false});
  $("search").value = "";
  $("name").textContent = $("crumb").textContent = state.table;
  document.title = state.table + " · Resolve Database";
  for (const link of $("tables").children) {
    if (link.dataset.name === state.table) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  $("count").textContent = "…";
  $("range").textContent = "";
  $("grid").replaceChildren();
  $("empty").hidden = true;
  $("viewport").scrollTo(0,0);
  dialog.close();
  snapshot = null;
  lastResult = null;
  clearTimeout(debounce); debounce = null;
  setTab(false);
  refresh();
}
function setTab(schema) {
  state.schema = schema;
  $("data").setAttribute("aria-pressed", String(!schema));
  $("structure").setAttribute("aria-pressed", String(schema));
  $("searchbox").hidden = schema;
  $("filter").hidden = !state.id || schema;
  $("filter").replaceChildren("id = " + state.id, icon("close"));
  $("filter").title = "Show all rows";
  document.querySelector(".pager").hidden = schema;
  $("hint").textContent = (schema ? "Column types and allowed null values from PostgreSQL." :
    "Select a row to inspect its values. Linked IDs open the related record.") +
    (state.table === "users" ? " Password hashes are hidden." : "");
  $("viewport").scrollTo(0,0);
  if (snapshot) renderTable(snapshot);
}

function connection(ok) {
  $("connection").classList.toggle("ok", ok);
  $("connection").title = ok ? "Connected" : "Connection interrupted";
  $("error").hidden = ok;
  if (!ok) $("error").textContent = "Couldn’t refresh this table. Check that PostgreSQL and the viewer are running. Visible rows may be out of date.";
}
async function refresh(auto = false) {
  if (auto && (pending || debounce || !live || document.hidden)) return;
  pending?.abort();
  const request = new AbortController();
  pending = request;
  const {table, page, q, sort, direction, id} = state;
  const params = new URLSearchParams({page, q, sort, direction});
  if (id) params.set("row_id", id);
  $("refresh").disabled = true;
  try {
    const response = await fetch("/api/" + table + "?" + params, {
      signal: request.signal, headers: {"X-Resolve-Viewer":"1"}, cache:"no-store"
    });
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== pending) return;
    const signature = JSON.stringify(result);
    const changed = signature !== lastResult;
    const previous = snapshot;
    state.page = result.page;
    state.sort = result.sort;
    snapshot = result;
    $("version").textContent = "PostgreSQL " + result.version;
    $("time").textContent = "Updated " + new Date().toLocaleTimeString();
    connection(true);
    if (!auto || changed) {
      for (const name of names) $("size-"+name).textContent = result.counts[name].toLocaleString();
      const count = result.counts[table];
      $("count").textContent = count.toLocaleString() + (count === 1 ? " row" : " rows");
      renderTable(result, auto && lastTable === table ? previous : null);
      lastResult = signature;
      lastTable = table;
    }
  } catch (err) {
    if (!request.signal.aborted) connection(false);
  } finally {
    if (pending === request) {
      pending = null;
      $("refresh").disabled = false;
    }
  }
}

function valueCell(parent, column, value, detail = false) {
  if (value === null) {
    parent.append(element("span", "NULL", "null"));
  } else if (column.link) {
    const target = button(value, event => {
      event.stopPropagation();
      go(column.link, value);
    }, "link");
    target.title = "Open " + column.link + " #" + value;
    target.append(icon("open"));
    parent.append(target);
  } else if (["role","priority","status"].includes(column.name)) {
    const badge = element("span", value, "badge");
    badge.dataset.value = value;
    parent.append(badge);
  } else if (column.type === "timestamptz" && !detail) {
    parent.append(element("time", new Date(value).toLocaleString(), "timestamp"));
    parent.title = value;
  } else {
    parent.textContent = value === "" ? '""' : String(value);
    if (typeof value === "number") parent.classList.add("numeric");
  }
}
function inspect(row) {
  selected = row;
  $("row-title").textContent = state.table + "  /  " + snapshot.keys.map(k=>k+" "+row[k]).join(" · ");
  $("details").replaceChildren();
  for (const col of snapshot.columns) {
    const section = element("section");
    const field = element("div");
    valueCell(field, col, row[col.name], true);
    section.append(element("small", col.name + "  ·  " + col.type), field);
    $("details").append(section);
  }
  $("captured").textContent = "Snapshot at " + new Date().toLocaleTimeString();
  $("copy").querySelector("span").textContent = "Copy JSON";
  dialog.showModal();
  $("details").scrollTop = 0;
}
function structure(data, head, body) {
  for (const title of ["#", "Column", "Type", "Key", "Nullable", "Related record"]) head.append(element("th", title));
  data.columns.forEach((col, index) => {
    const row = body.insertRow();
    const key = data.keys.includes(col.name);
    const types = [key ? "Primary" : "", col.link ? "Reference" : ""].filter(Boolean);
    const fields = [index+1, col.name, col.type, types.join(" · ") || "—", col.nullable ? "Yes":"No"];
    fields.forEach(value=>row.insertCell().textContent = value);
    const cell = row.insertCell();
    if (col.link) cell.append(button(col.link + ".id", ()=>go(col.link), "link"));
    else cell.textContent = "—";
  });
  $("range").textContent = data.columns.length + " visible columns";
}
function sortBy(name) {
  state.direction = state.sort === name && state.direction === "asc" ? "desc" : "asc";
  state.sort = name;
  state.page = 1;
  refresh();
}
function renderTable(data, old) {
  const grid = $("grid");
  const header = element("thead"), head = header.insertRow(), body = element("tbody");
  grid.classList.toggle("schema",state.schema);
  grid.replaceChildren(header,body);
  $("empty").hidden = true;
  if (state.schema) return structure(data,head,body);
  head.append(element("th","#"));
  for (const col of data.columns) {
    const th = element("th");
    const sort = button(col.name, ()=>sortBy(col.name));
    sort.dataset.sort = col.name;
    sort.title = "Sort by " + col.name;
    if (data.keys.includes(col.name)) sort.prepend(icon("key","key"));
    else if (col.link) sort.prepend(icon("link"));
    sort.append(element("small",col.type));
    if (data.sort === col.name) {
      th.setAttribute("aria-sort", state.direction === "asc" ? "ascending":"descending");
      sort.append(icon(state.direction === "asc" ? "up":"down"));
    }
    th.append(sort);
    head.append(th);
  }
  const start = (data.page-1)*data.size;
  const key = row => data.keys.map(k=>row[k]).join("/");
  const before = new Map(old?.rows.map(row=>[key(row), JSON.stringify(row)]));
  data.rows.forEach((record, index)=>{
    const row = body.insertRow();
    row.tabIndex = 0;
    if (old && before.get(key(record)) !== JSON.stringify(record)) row.classList.add("changed");
    row.insertCell().textContent = start + index + 1;
    for (const col of data.columns) valueCell(row.insertCell(), col, record[col.name]);
    row.onclick = ()=>inspect(record);
    row.onkeydown = event=>{
      if (event.target===row && event.key==="Enter") inspect(record);
    };
  });
  if (!data.rows.length) {
    const filtered = state.q || state.id;
    $("empty").hidden = false;
    $("empty").replaceChildren(icon(filtered?"search":"grid"),
      element("strong",filtered?"No matching rows":"No rows yet"),
      filtered ? button("Clear filters", ()=>go(state.table),"link") :
        "New records from Resolve will appear here.");
  }
  const pages = Math.max(1,Math.ceil(data.total/data.size));
  $("page").textContent = "Page " + data.page + " of " + pages;
  $("prev").disabled = data.page <= 1;
  $("next").disabled = data.page >= pages;
  $("range").textContent = data.total ?
    (start+1) + "–" + (start+data.rows.length) + " of " + data.total.toLocaleString() : "0 rows";
}

for (const name of names) {
  const link = button(name, ()=>go(name));
  link.dataset.name = name;
  link.prepend(icon("grid"));
  const count = element("span","–");
  count.id = "size-" + name;
  link.append(count);
  $("tables").append(link);
}
$("table-count").textContent = names.length;
$("data").onclick = ()=>setTab(false);
$("structure").onclick = ()=>setTab(true);
$("filter").onclick = ()=>go(state.table);
$("prev").onclick = ()=>{state.page--; refresh()};
$("next").onclick = ()=>{state.page++; refresh()};
$("refresh").onclick = ()=>refresh();
$("live").onclick = ()=>{
  live = !live;
  $("live").setAttribute("aria-pressed", String(live));
  if (live) refresh();
};
$("search").oninput = event=>{
  state.q = event.target.value.trim();
  state.page = 1;
  pending?.abort();
  clearTimeout(debounce); debounce = null;
  debounce = setTimeout(()=>{debounce=null;refresh()},180);
};
$("close").onclick = ()=>dialog.close();
dialog.onclick = event=>{if(event.clientX < dialog.getBoundingClientRect().left) dialog.close()};
$("copy").onclick = async ()=>{
  try {
    await navigator.clipboard.writeText(JSON.stringify(selected,null,2));
    $("copy").querySelector("span").textContent = "Copied";
  } catch {
    $("copy").querySelector("span").textContent = "Clipboard blocked";
  }
};
document.addEventListener("keydown",event=>{
  if (event.key==="/" && !dialog.open && !state.schema && event.target!==$("search")) {
    event.preventDefault();
    $("search").focus();
  }
});
window.addEventListener("hashchange",navigate);
document.addEventListener("visibilitychange",()=>refresh(true));
setInterval(()=>refresh(true),3000);
navigate();
