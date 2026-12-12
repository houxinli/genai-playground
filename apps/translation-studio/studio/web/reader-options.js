import { button, h, input, select } from "./ui.js";

function preference(key, fallback) {
  try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function remember(key, value) {
  try { localStorage.setItem(key, value); } catch {}
}
export { preference, remember };

export function readerOptions(shell, total, preserve, jump, focus) {
  function option(name, label, values, fallback) {
    const key = "translation-studio.reader-" + name;
    const stored = preference(key, fallback);
    const initial = values.some(([value]) => value === stored) ? stored : fallback;
    const control = select(values, initial, {"aria-label": label});
    shell.setAttribute("data-" + name, initial);
    control.addEventListener("change", () => preserve(() => {
      shell.setAttribute("data-" + name, control.value);
      remember(key, control.value);
    }));
    return h("label", {}, label, control);
  }
  const target = input({type:"number", inputmode:"numeric", min:1, max:total, required:true, "aria-label":"段号"});
  const form = h("form", {class:"reader-jump"}, "第", target, "段",
    h("button", {class:"button secondary", type:"submit"}, "跳转"));
  const close = () => {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    progress.setAttribute("aria-expanded", "false");
  };
  const panel = h("div", {id:"reader-options", class:"reader-options", hidden:true},
    h("div", {class:"reader-display"},
      option("font","字号",[["s","小"],["m","标准"],["l","大"],["xl","特大"]],"m"),
      option("spacing","行距",[["tight","紧凑"],["normal","标准"],["wide","宽松"]],"normal"),
      option("theme","主题",[["paper","原色"],["sepia","护眼"],["night","夜间"]],"paper")),
    form, button("收起", close, "quiet-button"));
  function toggle() {
    if (!panel.hidden) return close();
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    progress.setAttribute("aria-expanded", "true");
  }
  const attributes = {"aria-controls":"reader-options", "aria-expanded":"false"};
  const trigger = button("排版", toggle, "quiet-button", attributes);
  const progress = button("", toggle, "quiet-button reader-position", {...attributes, title:"按段号跳转"});
  let focused = false;
  const focusToggle = button("专注", () => preserve(() => {
    focused = !focused;
    focusToggle.setAttribute("aria-pressed", String(focused));
    focusToggle.textContent = focused ? "退出专注" : "专注";
    shell.classList.toggle("reader-focus", focused);
    focus();
  }), "quiet-button", {"aria-pressed":"false"});
  form.addEventListener("submit", event => {
    event.preventDefault();
    const index = Number(target.value) - 1;
    if (!Number.isInteger(index) || index < 0 || index >= total) return;
    close();
    jump(index);
  });
  function display({index, fraction, finished}) {
    const percent = finished ? 100 : Math.min(99, Math.floor(100 * (index + fraction) / total));
    progress.textContent = "第 " + (index + 1) + " / " + total + " 段 · " + (finished ? "已读完" : percent + "%");
    shell.style.setProperty("--reader-percent", percent + "%");
    if (panel.hidden) target.value = index + 1;
  }
  return {trigger, progress, panel, focusToggle, display, close};
}
