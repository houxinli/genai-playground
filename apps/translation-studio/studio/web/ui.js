export function h(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "value" || key === "checked" || key === "disabled") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child !== undefined && child !== null && child !== false) node.append(child);
  }
  return node;
}

export const icon = (name) => h("span", { class: "icon icon-" + name, "aria-hidden": "true" });
export const button = (label, onClick, style = "secondary", attributes = {}) =>
  h("button", { type: "button", class: "button " + style, onClick, ...attributes }, label);
export const linkButton = (label, href, style = "secondary", attributes = {}) =>
  h("a", { href, class: "button " + style, ...attributes }, label);
export const badge = (label, tone = "neutral") => h("span", { class: "badge " + tone }, label);
export const cell = (...content) => h("td", {}, content);

export function field(label, control, hint) {
  return h("label", { class: "field" }, h("span", { class: "field-label" }, label), control,
    hint && h("small", { class: "quiet" }, hint));
}

export function input(attributes = {}) {
  return h("input", { type: "text", autocomplete: "off", ...attributes });
}

export function select(options, selected = "", attributes = {}) {
  const node = h("select", attributes,
    options.map(([value, label]) => h("option", { value }, label)));
  node.value = selected;
  return node;
}

export function pageTitle(title, description, actions = [], parent = null) {
  return h("header", { class: "page-title" },
    h("div", {},
      parent && h("a", { class: "back-link", href: parent[1] }, "← ", parent[0]),
      h("h1", {}, title),
      description && h("p", {}, description)),
    actions.length > 0 && h("div", { class: "actions page-actions" }, actions));
}

export function panel(title, content, action = null, description = null) {
  return h("section", { class: "panel" },
    h("header", { class: "panel-heading" },
      h("div", {}, h("h2", {}, title), description && h("p", { class: "quiet" }, description)),
      action), content);
}

export function empty(title, description, action) {
  return h("div", { class: "empty" }, h("span", { class: "empty-mark", "aria-hidden": "true" }, "·"),
    h("h3", {}, title), h("p", {}, description), action);
}

export function feedback(text, type = "info") {
  return h("p", { class: "feedback " + type, role: type === "error" ? "alert" : "status" }, text);
}

export function loading() {
  return h("p", { class: "loading", role: "status" }, h("span", { class: "spinner", "aria-hidden": "true" }), "正在加载…");
}

export function pager(offset, limit, total, update) {
  if (total <= limit) return null;
  return h("nav", { class: "pager", "aria-label": "分页" },
    h("span", { class: "quiet" }, (offset + 1) + "–" + Math.min(offset + limit, total) + " / " + total),
    h("div", { class: "actions" },
      button("上一页", () => update(Math.max(0, offset - limit)), "quiet-button", { disabled: offset === 0 }),
      button("下一页", () => update(offset + limit), "quiet-button", { disabled: offset + limit >= total })));
}

export function submit(form, label, operation) {
  const message = h("div", { class: "form-message", "aria-live": "polite" });
  const save = h("button", { type: "submit", class: "button primary" }, label);
  form.append(h("div", { class: "actions form-actions" }, save), message);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    form.setAttribute("aria-busy", "true");
    message.replaceChildren(loading());
    try {
      const result = await operation();
      message.replaceChildren(...(result ? [feedback(result, "success")] : []));
    } catch (error) {
      if (error.name !== "AbortError") message.replaceChildren(feedback(error.message, "error"));
    } finally {
      save.disabled = false;
      form.removeAttribute("aria-busy");
    }
  });
  return form;
}
