export function readingProgress(context, doc, onError) {
  const writer = Array.from(crypto.getRandomValues(new Uint8Array(16)), x=>x.toString(16).padStart(2,"0")).join("");
  let seq = doc.reading?.seq, order = 0, acknowledged = 0;
  let pending = null, timer, saving = null, conflict = false;

  function flush(leaving = false) {
    clearTimeout(timer);
    if (conflict) return;
    if (saving && !leaving) return saving;
    if (!pending) return saving;
    const position = pending, serial = ++order;
    pending = null;
    const request = context.api("documents/" + doc.id + "/reading", {
      method: "PUT", keepalive: true,
      body: {...position, revision_id: doc.revision_id, expected_seq: seq, writer, order: serial},
    }).then(saved => {
      seq = Math.max(seq, saved.seq);
      acknowledged = Math.max(acknowledged, serial);
      if (context.active() && serial === order) onError("");
    }).catch(error => {
      if (serial !== order || serial <= acknowledged) return;
      conflict = error.status === 409;
      pending ??= position;
      const message = conflict ? "阅读进度或原文已在其他页面更新。重新打开作品后可继续同步。" : "进度暂未保存，联网后将重试。";
      if (context.active()) {
        onError(message);
        context.notify(message, "error");
      }
      return {error:conflict ? message : "上次阅读位置未能同步，请检查网络。"};
    }).finally(() => {
      if (request === saving) saving = null;
      if (!saving && pending && acknowledged >= serial) return flush();
    });
    saving = request;
    return request;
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
