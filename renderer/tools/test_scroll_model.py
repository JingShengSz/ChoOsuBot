"""scroll.py 的单元测试：对照 lazer MultiplierControlPoint / SequentialScrollAlgorithm 的语义手算。

运行：python3 renderer/tools/test_scroll_model.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mania_render.models import HitObject, OsuBeatmap, TimingPoint  # noqa: E402
from mania_render.playfield import build_geometry, y_for_time  # noqa: E402
from mania_render.models import ManiaSkinBlock  # noqa: E402
from mania_render.scroll import build_scroll_model  # noqa: E402


def _bm(timings, objects=None):
    bm = OsuBeatmap(mode=3)
    bm.timings = timings
    bm.hit_objects = objects or [HitObject(flags=1, start_time=10000, end_time=10000, column=0, is_hold=False)]
    return bm


def test_constant_map_no_model():
    bm = _bm([TimingPoint(time=0, beat_length=500.0, is_red_line=True)])
    model = build_scroll_model(bm)
    assert model is not None and model.is_constant, "单 BPM 无 SV 应为恒速"
    # 恒速模型下位置公式与 Constant 一致
    assert abs(model.position_at(5000) - model.position_at(4000) - 1000.0) < 1e-6


def test_green_line_sv_multiplier():
    # 红线 120BPM(500ms) + 绿线 -50 → SV=2x
    bm = _bm([
        TimingPoint(time=0, beat_length=500.0, is_red_line=True),
        TimingPoint(time=2000, beat_length=-50.0, is_red_line=False),
    ])
    model = build_scroll_model(bm)
    assert model is not None
    assert abs(model.mults[0] - 1.0) < 1e-9, "首段倍率应为 1"
    assert abs(model.mults[-1] - 2.0) < 1e-9, "绿线 -50 应为 2x"
    # Sequential 积分：1000-2000ms 走 1x（1000 单位），2000-4000ms 走 2x（4000 单位）
    d = model.position_at(4000) - model.position_at(1000)
    assert abs(d - (1000 * 1.0 + 2000 * 2.0)) < 1e-6


def test_red_line_resets_sv():
    bm = _bm([
        TimingPoint(time=0, beat_length=500.0, is_red_line=True),
        TimingPoint(time=1000, beat_length=-50.0, is_red_line=False),   # 2x
        TimingPoint(time=2000, beat_length=500.0, is_red_line=True),    # 红线重置 SV=1
    ])
    model = build_scroll_model(bm)
    assert model is not None
    assert abs(model.mults[-1] - 1.0) < 1e-9, "红线后 SV 应重置为 1"


def test_bpm_change_changes_speed():
    # 最常见 BeatLength = 500（0-10000ms），后半 BPM 加倍（250ms）→ 倍率 ×2
    bm = _bm(
        [
            TimingPoint(time=0, beat_length=500.0, is_red_line=True),
            TimingPoint(time=5000, beat_length=250.0, is_red_line=True),
        ],
        objects=[HitObject(flags=1, start_time=9000, end_time=9000, column=0, is_hold=False)],
    )
    model = build_scroll_model(bm)
    assert model is not None
    assert abs(model.mults[0] - 1.0) < 1e-9, "最常见段倍率应为 1"
    assert abs(model.mults[-1] - 2.0) < 1e-9, "BPM 加倍段倍率应为 2（500/250）"


def test_most_common_beat_length_weighting():
    # 0-8000ms 是 500，8000-10000ms 是 250 → 最常见仍是 500
    bm = _bm(
        [
            TimingPoint(time=0, beat_length=500.0, is_red_line=True),
            TimingPoint(time=8000, beat_length=250.0, is_red_line=True),
        ],
        objects=[HitObject(flags=1, start_time=9900, end_time=9900, column=0, is_hold=False)],
    )
    model = build_scroll_model(bm)
    assert model is not None
    assert abs(model.mults[0] - 1.0) < 1e-9
    assert abs(model.mults[-1] - 2.0) < 1e-9


def test_same_time_collapse_and_trim():
    bm = _bm([
        TimingPoint(time=1000, beat_length=500.0, is_red_line=True),
        TimingPoint(time=1000, beat_length=-25.0, is_red_line=False),  # 同时刻绿线 4x，应生效
        TimingPoint(time=99999, beat_length=250.0, is_red_line=True),  # 最后物件之后，应被裁掉
    ])
    model = build_scroll_model(bm)
    assert model is not None
    assert len(model.times) == 1, "同时刻应合并、末尾越界点应裁掉"
    assert abs(model.mults[0] - 4.0) < 1e-9


def test_y_for_time_matches_constant_when_nsv():
    bm = _bm([
        TimingPoint(time=0, beat_length=500.0, is_red_line=True),
        TimingPoint(time=2000, beat_length=-50.0, is_red_line=False),
    ])
    block = ManiaSkinBlock(keys=4, column_width=[76.8] * 4, hit_position=900.0)
    g_const = build_geometry(block, scroll_speed=30.0, scroll=None)
    g_sv = build_geometry(block, scroll_speed=30.0, scroll=build_scroll_model(bm))
    now = 3000.0
    t = 3500.0
    y_const = y_for_time(g_const, t, now)
    y_sv = y_for_time(g_sv, t, now)
    # NSV: rel = 500/time_range；SV 2x 段: rel = 1000/time_range → 更靠上（y 更小）
    assert abs(y_const - (g_const.hit_y - 500.0 / g_const.time_range * g_const.scroll_len)) < 1e-6
    assert y_sv < y_const, "2x SV 段同时间差的 note 应离判定线更远"
    assert abs(y_sv - (g_sv.hit_y - 1000.0 / g_sv.time_range * g_sv.scroll_len)) < 1e-6


def test_picklable_for_process_pool():
    import pickle

    bm = _bm([
        TimingPoint(time=0, beat_length=500.0, is_red_line=True),
        TimingPoint(time=2000, beat_length=-50.0, is_red_line=False),
    ])
    model = build_scroll_model(bm)
    assert model is not None
    clone = pickle.loads(pickle.dumps(model))
    assert abs(clone.position_at(3000) - model.position_at(3000)) < 1e-9


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)} 个测试全部通过")
