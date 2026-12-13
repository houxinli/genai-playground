import { exchangePanel } from "./agent-exchange.js";
import { badge, button, feedback, field, h, input, linkButton, loading, select } from "./ui.js";

export function macStatus(config) {
  if (!config.codex_paired) return badge("Mac 未配对");
  return config.codex_online ? badge("Mac 在线", "translated") : badge("Mac 离线", "stale");
}

function scopeLabel(works, indices) {
  if (works.length > 1) return "批量翻译 · " + works.length + " 篇全文";
  const range = indices ? "第 " + indices.map(i => i + 1).join("、") + " 段" : "全文 · " + works[0].segment_count + " 段";
  return range + " · " + works[0].title;
}

function manualExchange(context, works, close) {
  const exchange = (work) => exchangePanel(context, work, () => {
    close();
    context.navigate("read/" + work.id);
  });
  if (works.length === 1) return exchange(works[0]);
  const selection = select(works.map(work => [work.id, work.title]), works[0].id);
  const content = h("div", {}, exchange(works[0]));
  selection.addEventListener("change", () => {
    content.replaceChildren(exchange(works.find(work => work.id === selection.value)));
  });
  return h("div", { class: "stack" }, field("每篇单独交换任务包", selection), content);
}

function enqueue(context, work, indices, executor) {
  const payload = {
    executor, document_id: work.id, revision_id: work.revision_id, base_version_id: work.current_version_id,
  };
  if (indices) payload.segment_indices = indices;
  return context.api("jobs", { method: "POST", body: { kind: "translate", payload } });
}

export async function openTranslation(context, { works, indices, retryJob, onBatchComplete }) {
  let busy = false;
  const content = h("div", { class: "stack" }, loading());
  const close = button("关闭", () => dialog.close(), "quiet-button");
  const dialog = h("dialog", {
    class: "dialog translation-dialog", "aria-labelledby": "translation-heading",
    onClose: () => dialog.remove(), onCancel: (event) => { if (busy) event.preventDefault(); },
  }, h("div", { class: "panel-heading" }, h("h2", { id: "translation-heading" }, "选择翻译方式"), close), content);
  context.root.append(dialog);
  dialog.showModal();

  let config;
  try {
    config = await context.api("config");
    if (!context.active() || !dialog.open) return;
    if (retryJob) {
      const previous = retryJob.payload;
      const work = await context.api("documents/" + previous.document_id + "?limit=1");
      if (work.revision_id !== previous.revision_id || work.current_version_id !== previous.base_version_id) {
        content.replaceChildren(feedback("原文或译文已更新，请核对当前版本后重新选择翻译范围。", "warning"),
          linkButton("查看当前版本", "#/library/" + work.id));
        return;
      }
      works = [work];
      indices = previous.segment_indices;
    }
  } catch (error) {
    if (context.active() && dialog.open) content.replaceChildren(feedback(error.message, "error"));
    return;
  }
  if (!context.active() || !dialog.open) return;

  let executor;
  const canRetry = () => retryJob && (retryJob.payload.executor || "api") === executor &&
    (executor !== "api" || retryJob.payload.model === config.model);
  const manual = h("div", { class: "manual-exchange", hidden: true });
  const status = h("div", { class: "form-message", "aria-live": "polite" });
  const submit = button("提交翻译", submitChoice, "primary", { disabled: true });
  const choices = h("fieldset", { class: "translation-methods", "aria-label": "翻译方式" },
    method("codex", "Codex", macStatus(config), !config.codex_paired,
      !config.codex_paired ? "请先配对已登录 Codex 的 Mac，或选择其他方式。"
        : "通过 Mac 上已登录的 ChatGPT 账号翻译，确认提交后才会使用 Codex 额度。不同作品最多两篇并行，同一篇按顺序翻译。" +
          (config.codex_online ? "提交后可关闭页面。" : "任务将排队等待 Mac 上线，可关闭页面。")),
    method("api", "API", badge(config.llm_configured ? "已配置" : "未配置", config.llm_configured ? "translated" : "neutral"),
      !config.llm_configured, config.llm_configured ? "调用 " + config.model + "，用量由 API 服务商计费。"
        : "请先在服务端配置模型、API 地址和密钥。"),
    method("agent", "外部 Agent", badge("手动"), Boolean(indices),
      indices ? "JSON 任务包仅支持全文，单段可在审校页手动编辑。"
        : "下载 JSON 任务包，交给外部 Agent 或翻译技能（Skill）处理，再导入结果。"));
  content.replaceChildren(h("p", { class: "quiet translation-scope" }, scopeLabel(works, indices)),
    ...[retryJob?.payload?.executor==="codex" && retryJob.completed>0 &&
      feedback("此前完成 "+retryJob.completed+" 段。重试 Codex 时会校验并复用本机保留的批次。")].filter(Boolean),
    ...[works.some(work => work.current_version_id) && h("p", {class:"quiet"}, "重译成功后会切换到新版本，旧译文仍可在审校页查看。")].filter(Boolean),
    choices, manual, submit, status);

  function method(value, title, state, disabled, description) {
    const radio = input({ type: "radio", name: "executor", value, disabled });
    radio.addEventListener("change", () => {
      if (busy || disabled || !radio.checked) return;
      executor = value;
      status.replaceChildren();
      submit.disabled = false;
      submit.hidden = value === "agent";
      submit.textContent = (canRetry() ? "重试 " : "提交 ") + title + " 翻译";
      manual.hidden = !submit.hidden;
      if (submit.hidden && !manual.childElementCount) {
        manual.append(manualExchange(context, works, () => dialog.close()));
      }
    });
    return h("label", { class: "translation-method" }, radio,
      h("span", {}, h("span", { class: "actions" }, h("strong", {}, title), state),
        h("span", { class: "quiet" }, description)));
  }

  async function submitChoice() {
    if (busy || !executor || executor === "agent") return;
    busy = choices.disabled = submit.disabled = close.disabled = true;
    status.replaceChildren(loading());
    try {
      if (onBatchComplete) {
        const queued = [];
        const errors = [];
        for (const work of works) {
          if (!context.active()) return;
          try {
            await enqueue(context, work, indices, executor);
            queued.push(work);
          } catch (error) {
            errors.push(error.message);
          }
          status.textContent = "已处理 " + (queued.length + errors.length) + " / " + works.length + " 篇";
        }
        if (!context.active()) return;
        onBatchComplete(queued);
        dialog.close();
        const message = "已加入 " + queued.length + " 个翻译任务。";
        if (errors.length) context.notify(message + errors.length + " 篇未加入。" + errors[0], "error");
        else {
          context.notify(message);
          context.navigate("jobs");
        }
      } else {
        const job = canRetry() ? await context.api("jobs/" + retryJob.id + "/retry", { method: "POST" })
          : await enqueue(context, works[0], indices, executor);
        if (!context.active()) return;
        dialog.close();
        context.notify("翻译任务已加入队列。");
        context.navigate("jobs/" + job.id);
      }
    } catch (error) {
      if (context.active()) status.replaceChildren(feedback(error.message, "error"));
    } finally {
      busy = choices.disabled = submit.disabled = close.disabled = false;
    }
  }
}
