"""lazer Sequential 变速滚动：.osu timing 点 → 时间→滚动位置 的积分映射。

对应 osu-master（ppy/osu）实现：
- LegacyBeatmapDecoder.handleTimingPoint：绿线（负 beatLength）→ EffectControlPoint.ScrollSpeed = 100 / -beatLength；
  红线同时挂一个 ScrollSpeed = 1 的 effect 点（SV 重置）。
- DrawableScrollingRuleset.load：合并 timing + effect 点为 MultiplierControlPoint，
  Multiplier = Velocity × ScrollSpeed × BaseBeatLength / BeatLength。
- DrawableManiaRuleset：Velocity = 1，BaseBeatLength = GetMostCommonBeatLength()（mania 原生图），
  即最终倍率 = ScrollSpeed × 最常见BeatLength ÷ 当前BeatLength —— BPM 变化本身就会改变下落速度。
- SequentialScrollAlgorithm：沿时间轴对倍率积分，位置 = 相对位移 × scrollLength。

NSV（无变速）就是不构建本模型：渲染器回退到 y_for_time 的 Constant 公式。
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .models import OsuBeatmap, TimingPoint

# TimingControlPoint.DEFAULT_BEAT_LENGTH
DEFAULT_BEAT_LENGTH = 1000.0


def _most_common_beat_length(reds: list[TimingPoint], last_object_ms: float) -> float:
    """Beatmap.GetMostCommonBeatLength：按时长加权取最常见 BeatLength。

    第一根红线从 0ms 起算时长（osu-stable 兼容，lazer 注释明确为 mania 滚动保留），
    最后一根延伸到最后一个物件；超过最后物件的红线时长为 0。
    """
    if not reds:
        return DEFAULT_BEAT_LENGTH
    reds = sorted(reds, key=lambda t: t.time)
    durations: dict[float, float] = {}
    n = len(reds)
    for i, t in enumerate(reds):
        if t.time > last_object_ms:
            duration = 0.0
        else:
            current = 0.0 if i == 0 else t.time
            nxt = last_object_ms if i == n - 1 else reds[i + 1].time
            duration = max(0.0, nxt - current)
        key = round(t.beat_length * 1000) / 1000
        durations[key] = durations.get(key, 0.0) + duration
    if not durations:
        return DEFAULT_BEAT_LENGTH
    best = max(durations.items(), key=lambda kv: kv[1])[0]
    if best == 0:
        return DEFAULT_BEAT_LENGTH
    lo = min(t.beat_length for t in reds)
    hi = max(t.beat_length for t in reds)
    return min(hi, max(lo, best))


class ScrollModel:
    """SequentialScrollAlgorithm 的积分映射：position_at(t) = ∫ multiplier dt（ms·倍率 单位）。

    用法：px 位移 = (position_at(t) - position_at(now)) / time_range × scroll_len。
    纯数据（list of float），可随 Renderer 一起被 pickle 进进程池。
    """

    __slots__ = ("times", "mults", "pos")

    def __init__(self, points: list[tuple[float, float]]) -> None:
        if not points:
            raise ValueError("ScrollModel needs at least one control point")
        self.times = [float(p[0]) for p in points]
        self.mults = [float(p[1]) for p in points]
        self.pos = [0.0]
        for i in range(len(points) - 1):
            dt = self.times[i + 1] - self.times[i]
            self.pos.append(self.pos[-1] + dt * self.mults[i])

    def position_at(self, t_ms: float) -> float:
        """t 时刻的累计滚动位置。首点之前按首点倍率向前延伸，末点之后按末点倍率延伸。"""
        i = bisect_right(self.times, t_ms) - 1
        if i < 0:
            i = 0
        return self.pos[i] + (t_ms - self.times[i]) * self.mults[i]

    @property
    def min_multiplier(self) -> float:
        return min(self.mults)

    @property
    def max_multiplier(self) -> float:
        return max(self.mults)

    @property
    def is_constant(self) -> bool:
        return all(abs(m - 1.0) < 1e-9 for m in self.mults)


def build_scroll_model(bm: OsuBeatmap) -> ScrollModel | None:
    """从谱面 timing 点构建 Sequential 变速模型；无可变速信息时返回 None（恒速）。

    仅处理 mania 原生图语义（渲染器也只接受 Mode: 3）：SV 绿线与 BPM 红线都参与倍率。
    """
    last_object_ms = float(bm.end_time_ms)
    reds = [t for t in bm.timings if t.is_red_line and t.beat_length > 0]
    base_beat_length = _most_common_beat_length(reds, last_object_ms)

    # (time, 文件顺序, kind, value)；kind 0 = timing(BeatLength)，1 = effect(ScrollSpeed)
    events: list[tuple[float, int, int, float]] = []
    order = 0
    for t in bm.timings:
        if t.is_red_line:
            if t.beat_length > 0:
                events.append((float(t.time), order, 0, t.beat_length))
                order += 1
            # 红线同时把 SV 重置为 1（decoder 对每条红线也写 ScrollSpeed=1 的 effect 点）
            events.append((float(t.time), order, 1, 1.0))
            order += 1
        else:
            sv = 100.0 / -t.beat_length if t.beat_length < 0 else 1.0
            events.append((float(t.time), order, 1, sv))
            order += 1

    if not events:
        return None

    events.sort(key=lambda e: (e[0], e[1]))
    last_beat_length = DEFAULT_BEAT_LENGTH
    last_scroll_speed = 1.0
    points: list[tuple[float, float]] = []
    for time, _order, kind, value in events:
        if kind == 0:
            last_beat_length = value
        else:
            last_scroll_speed = value
        # MultiplierControlPoint.Multiplier（mania: Velocity=1，Base=最常见BeatLength）
        points.append((time, last_scroll_speed * base_beat_length / last_beat_length))

    # DrawableScrollingRuleset：裁掉最后物件之后的点；同一时刻取最后一个
    collapsed: dict[float, float] = {}
    for time, mult in points:
        if time <= last_object_ms:
            collapsed[time] = mult
    if not collapsed:
        return None
    ordered = sorted(collapsed.items())
    return ScrollModel(ordered)


@dataclass(frozen=True)
class ScrollSummary:
    """CLI/HUD 展示用的变速概况。"""

    min_multiplier: float
    max_multiplier: float
    point_count: int


def summarize(model: ScrollModel | None) -> ScrollSummary | None:
    if model is None:
        return None
    return ScrollSummary(model.min_multiplier, model.max_multiplier, len(model.times))
