export function readingProgress(context, doc, onError) {
  let seq = doc.reading?.seq;
  let pending = null, timer, saving = false, conflict = false;

  async function flush() {
    clearTimeout(timer);
    if (!pending || saving || conflict) return;
    const position = pending;
    pending = null;
    saving = true;
    try {
      const saved = await context.api("documents/" + doc.id + "/reading", {
        method: "PUT", keepalive: true,
        body: {...position, revision_id: doc.revision_id, expected_seq: seq},
      });
      seq = saved.seq;
      saving = false;
      if (context.active()) onError("");
      if (pending) await flush();
    } catch (error) {
      saving = false;
      conflict = error.status === 409;
      pending ??= position;
      if (context.active()) {
        const message = conflict ? "阅读进度或原文已更新。请重新打开作品，当前页面已停止同步。" : "进度未保存，请检查网络后重试。";
        onError(message);
        context.notify(message, "error");
      }
    }
  }

  function update(position, immediate = false) {
    if (!doc.reading || document.hidden || conflict) return;
    pending = position;
    clearTimeout(timer);
    if (immediate) flush();
    else timer = setTimeout(flush, 650);
  }
  return {update, flush};
}

export function currentParagraph(views, line) {
  let last;
  for (const [index, view] of views) {
    const {top, bottom, height} = view.element.getBoundingClientRect();
    last = index;
    if (bottom > line) {
      const fraction = Math.max(0, (line - top) / Math.max(height, 1));
      return {index, fraction: Number(fraction.toFixed(4))};
    }
  }
  return {index: last, fraction: 1};
}
