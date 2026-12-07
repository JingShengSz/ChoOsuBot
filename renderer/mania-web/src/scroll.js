// lazer Sequential 变速滚动（mania_render/scroll.py 的 JS 移植，语义保持一致）：
//   绿线（负 beatLength）→ ScrollSpeed = 100 / -beatLength；红线同时把 SV 重置为 1。
//   Multiplier = ScrollSpeed × 最常见BeatLength ÷ 当前BeatLength（mania 原生图，Velocity=1）。
//   SequentialScrollAlgorithm：沿时间轴对倍率积分，位移 = 积分差 / timeRange × scrollLen。
// NSV（无变速）= 不构建模型，drawFrame 回退到 Constant 公式。

const DEFAULT_BEAT_LENGTH = 1000.0;

// Beatmap.GetMostCommonBeatLength：按时长加权取最常见 BeatLength；
// 第一根红线从 0ms 起算（stable 兼容），最后一根延伸到最后物件。
function mostCommonBeatLength(reds, lastObjectMs) {
  if (!reds.length) return DEFAULT_BEAT_LENGTH;
  const sorted = [...reds].sort((a, b) => a.time - b.time);
  const durations = new Map();
  for (let i = 0; i < sorted.length; i++) {
    const t = sorted[i];
    let duration = 0;
    if (t.time <= lastObjectMs) {
      const current = i === 0 ? 0 : t.time;
      const next = i === sorted.length - 1 ? lastObjectMs : sorted[i + 1].time;
      duration = Math.max(0, next - current);
    }
    const key = Math.round(t.beatLen * 1000) / 1000;
    durations.set(key, (durations.get(key) || 0) + duration);
  }
  if (!durations.size) return DEFAULT_BEAT_LENGTH;
  let best = 0, bestDur = -1;
  for (const [bl, d] of durations) if (d > bestDur) { best = bl; bestDur = d; }
  if (best === 0) return DEFAULT_BEAT_LENGTH;
  const lo = Math.min(...sorted.map(t => t.beatLen));
  const hi = Math.max(...sorted.map(t => t.beatLen));
  return Math.min(hi, Math.max(lo, best));
}

/** 从谱面 timing 点构建 Sequential 变速模型；无可变速信息时返回 null（恒速）。 */
export function buildScrollModel(bm) {
  const timings = bm.timings || [];
  const lastObjectMs = (bm.hitObjects || []).reduce((m, h) => Math.max(m, h.endTime ?? h.time), 0);
  const reds = timings.filter(t => t.isRed && t.beatLen > 0);
  const base = mostCommonBeatLength(reds, lastObjectMs);

  // 事件流：红线 → timing 事件 + SV 重置为 1 的 effect 事件；绿线 → effect(SV)。
  const events = [];
  let order = 0;
  for (const t of timings) {
    if (t.isRed) {
      if (t.beatLen > 0) events.push({ time: t.time, order: order++, kind: 0, value: t.beatLen });
      events.push({ time: t.time, order: order++, kind: 1, value: 1.0 });
    } else {
      const sv = t.beatLen < 0 ? 100.0 / -t.beatLen : 1.0;
      events.push({ time: t.time, order: order++, kind: 1, value: sv });
    }
  }
  if (!events.length) return null;
  events.sort((a, b) => a.time - b.time || a.order - b.order);

  let lastBeatLength = DEFAULT_BEAT_LENGTH, lastScrollSpeed = 1.0;
  const collapsed = new Map(); // time -> multiplier（同一时刻取最后一个；裁掉最后物件之后）
  for (const e of events) {
    if (e.kind === 0) lastBeatLength = e.value; else lastScrollSpeed = e.value;
    if (e.time <= lastObjectMs) collapsed.set(e.time, lastScrollSpeed * base / lastBeatLength);
  }
  if (!collapsed.size) return null;

  const times = [...collapsed.keys()].sort((a, b) => a - b);
  const mults = times.map(t => collapsed.get(t));
  const pos = [0];
  for (let i = 0; i < times.length - 1; i++)
    pos.push(pos[i] + (times[i + 1] - times[i]) * mults[i]);

  const positionAt = (t) => {
    // 最后一个 time <= t 的控制点；首点之前用首点倍率向前延伸
    let lo = 0, hi = times.length; // bisect_right
    while (lo < hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) lo = mid + 1; else hi = mid; }
    const i = Math.max(0, lo - 1);
    return pos[i] + (t - times[i]) * mults[i];
  };

  return {
    times, mults, positionAt,
    minMult: Math.min(...mults),
    maxMult: Math.max(...mults),
    isConstant: mults.every(m => Math.abs(m - 1) < 1e-9),
  };
}

/** note 时间 t 相对 nowMs 的滚动位移（像素，判定线为原点，向上为正）。
 *  g.scroll 存在 → Sequential；否则 Constant（NSV）。 */
export function scrollOffsetPx(g, t, nowMs) {
  if (g.scroll) return (g.scroll.positionAt(t) - g.scroll.positionAt(nowMs)) / g.timeRange * g.hitY;
  return (t - nowMs) / g.timeRange * g.hitY;
}

/** 变速下的额外可见窗系数：慢速段 note 在屏上停留 timeRange/minMult 毫秒。恒速返回 0。 */
export function svSpanMultiplier(g) {
  return g.scroll ? 1.25 / Math.max(0.05, g.scroll.minMult) : 0;
}
