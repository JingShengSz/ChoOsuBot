// Seam check for the lazer Sequential scroll port in `mania-web/src/scroll.js`:
//   * red lines set BeatLength AND reset SV to 1; green lines set SV = 100 / -beatLength.
//   * Multiplier = SV × mostCommonBeatLength ÷ currentBeatLength (BPM changes scroll too).
//   * `scrollOffsetPx` falls back to the Constant formula when there is no model (NSV).
// `scroll.js` is DOM-free, so it can be imported and exercised directly.
//
// Run: node tools/test_scroll.mjs
import { buildScrollModel, scrollOffsetPx, svSpanMultiplier } from '../mania-web/src/scroll.js';

const fails = [];
const near = (a, b, eps = 1e-9) => Math.abs(a - b) <= eps;
const check = (name, ok, detail = '') => {
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : '  ' + detail}`);
  if (!ok) fails.push(name);
};

const bm = (timings, lastObjectMs = 10000) => ({
  timings,
  hitObjects: [{ time: lastObjectMs, endTime: lastObjectMs, column: 0 }],
});

// 1. Single red, no green: multiplier 1 everywhere → constant.
{
  const m = buildScrollModel(bm([{ time: 0, beatLen: 500, isRed: true }]));
  check('constant map builds a model', !!m);
  check('constant map isConstant', m.isConstant === true);
  check('constant map min/max multiplier', near(m.minMult, 1) && near(m.maxMult, 1));
}

// 2. BPM halving at 5000ms doubles the multiplier (500 base ÷ 250 current).
{
  const m = buildScrollModel(bm([
    { time: 0, beatLen: 500, isRed: true },
    { time: 5000, beatLen: 250, isRed: true },
  ]));
  check('bpm change: mult at t=0 is 1', near(m.mults[m.times.indexOf(0)], 1));
  check('bpm change: mult at t=5000 is 2', near(m.mults[m.times.indexOf(5000)], 2));
  check('bpm change: integrated position at 10000', near(m.positionAt(10000), 15000),
    `got ${m.positionAt(10000)}`);
  check('bpm change: not constant', m.isConstant === false);
}

// 3. Green line SV=2 at 6000ms; red line afterwards resets SV to 1.
{
  const m = buildScrollModel(bm([
    { time: 0, beatLen: 500, isRed: true },
    { time: 6000, beatLen: -50, isRed: false },
    { time: 8000, beatLen: 500, isRed: true },
  ]));
  check('green sv: mult at t=6000 is 2', near(m.mults[m.times.indexOf(6000)], 2));
  check('red resets sv: mult at t=8000 is 1', near(m.mults[m.times.indexOf(8000)], 1));
}

// 4. scrollOffsetPx: with a model it integrates, without one it is the Constant line.
{
  const m = buildScrollModel(bm([
    { time: 0, beatLen: 500, isRed: true },
    { time: 5000, beatLen: 250, isRed: true },
  ]));
  const gSeq = { scroll: m, timeRange: 1000, hitY: 500 };
  // now=5000, note at 6000: (P(6000)-P(5000))/1000*500 = (7000-5000)/1000*500 = 1000
  check('sequential offset', near(scrollOffsetPx(gSeq, 6000, 5000), 1000),
    `got ${scrollOffsetPx(gSeq, 6000, 5000)}`);
  const gConst = { timeRange: 1000, hitY: 500 };
  check('constant fallback offset', near(scrollOffsetPx(gConst, 6000, 5000), 500),
    `got ${scrollOffsetPx(gConst, 6000, 5000)}`);
}

// 5. svSpanMultiplier: 0 without a model, 1.25/minMult with one (min clamp 0.05).
{
  check('span without model is 0', svSpanMultiplier({ timeRange: 1000 }) === 0);
  const m = buildScrollModel(bm([
    { time: 0, beatLen: 500, isRed: true },
    { time: 5000, beatLen: 250, isRed: true },
  ]));
  check('span with model', near(svSpanMultiplier({ scroll: m }), 1.25),
    `got ${svSpanMultiplier({ scroll: m })}`);
}

// 6. No timing events at all → null (caller keeps Constant scrolling).
{
  const m = buildScrollModel({ timings: [], hitObjects: [] });
  check('no timings → null', m === null);
}

console.log();
if (fails.length) {
  console.error(`${fails.length} 个测试失败：${fails.join(', ')}`);
  process.exit(1);
}
console.log('全部通过');
