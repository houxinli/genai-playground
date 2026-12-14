export function readerWindow(total, requested, size = 60) {
  const pages = Math.max(1, Math.ceil(total / size));
  const page = Math.max(0, Math.min(pages - 1, requested));
  const start = page * size;
  const end = Math.min(total, start + size);
  const offset = Math.max(0, start - 1);
  return { page, pages, start, end, offset, limit: Math.max(1, Math.min(total, end + 1) - offset) };
}

export function readingMode(value, translated) {
  return translated && ["ja", "zh", "both"].includes(value) ? value : "ja";
}

export class TouchTap {
  static sentence(text,start,end) {
    const chars=Array.from(text),stop=/[。！？!?]/u;
    while(start>0 && !stop.test(chars[start-1]))start--;
    while(end<chars.length && !stop.test(chars[end-1]))end++;
    while(end<chars.length && /[」』”]/u.test(chars[end]))end++;
    return {start,end};
  }
  constructor() { this.cancel(); }

  start(event, index) {
    if (event.pointerType !== "touch") return;
    if (!event.isPrimary) { this.cancel(); return; }
    this.down = { id: event.pointerId, x: event.clientX, y: event.clientY, index, time: event.timeStamp };
  }

  move(event) {
    if (this.down && Math.hypot(event.clientX - this.down.x, event.clientY - this.down.y) > 10) this.cancel();
  }

  end(event, index) {
    const down = this.down;
    this.down = null;
    if (!down || event.pointerType !== "touch" || down.id !== event.pointerId || down.index !== index) return false;
    if (event.timeStamp - down.time > 300) { this.cancel(); return false; }
    const current = { time: event.timeStamp, x: event.clientX, y: event.clientY, index };
    const previous = this.last;
    this.last = current;
    if (previous && index === previous.index && current.time - previous.time >= 40 &&
        current.time - previous.time <= 400 && Math.hypot(current.x - previous.x, current.y - previous.y) <= 24) {
      this.last = null;
      return true;
    }
    return false;
  }

  cancel() { this.down = null; this.last = null; }
}
