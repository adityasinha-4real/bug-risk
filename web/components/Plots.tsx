import { pct, results, signed } from "@/lib";

function Mark({ at, label, children }: { at: number; label: string; children: React.ReactNode }) {
  return (
    <span className="hit" style={{ left: `${at}%` }} tabIndex={0} role="img" aria-label={label}>
      {children}<span className="tip" aria-hidden>{label}</span>
    </span>
  );
}

function Plot({ ticks, at, format, zero, row }: {
  ticks: number[]; at: (x: number) => number; format: (x: number) => string; zero: number;
  row: (r: (typeof results.repos)[number]) => React.ReactNode;
}) {
  return (
    <div className="plot">
      {results.repos.map((r) => (
        <div key={r.repo} style={{ display: "contents" }}>
          <div className="name">{r.repo}</div>
          <div className="lane">
            {ticks.map((t) => <span key={t} className={t === zero ? "rule zero" : "rule"} style={{ left: `${at(t)}%` }} />)}
            {row(r)}
          </div>
        </div>
      ))}
      <div />
      <div className="ticks">{ticks.map((t) => <span key={t} style={{ left: `${at(t)}%` }}>{format(t)}</span>)}</div>
    </div>
  );
}

const steps = (from: number, to: number, step: number) =>
  Array.from({ length: Math.round((to - from) / step) + 1 }, (_, i) => from + i * step);

export function PrecisionPlot() {
  const f = results.final;
  const top = Math.ceil(Math.max(...results.repos.flatMap((r) => [r.churn, r.models[f].p])) * 10 + 0.2) / 10;
  const at = (x: number) => 2 + (94 * x) / top;
  return (
    <Plot ticks={steps(0, top, 0.1)} zero={0} at={at} format={(t) => `${Math.round(100 * t)}%`} row={(r) => (
      <>
        <Mark at={at(r.base)} label={`Base rate ${pct(r.base)}`}><span className="base" /></Mark>
        <Mark at={at(r.churn)} label={`Churn ${pct(r.churn)}`}><span className="dot" style={{ background: "var(--churn)" }} /></Mark>
        <Mark at={at(r.models[f].p)} label={`Model ${pct(r.models[f].p)}`}><span className="dot" style={{ background: "var(--model)" }} /></Mark>
      </>
    )} />
  );
}

export function DifferencePlot() {
  const f = results.final;
  const reach = Math.ceil(Math.max(...results.repos.flatMap((r) => [-r.models[f].low, r.models[f].high])) * 20) / 20;
  const at = (x: number) => 50 + (47 * x) / reach;
  return (
    <Plot ticks={steps(-reach, reach, 0.05).map((t) => Math.round(t * 100) / 100)} zero={0} at={at}
      format={(t) => (t === 0 ? "0" : signed(t).replace(".0", ""))} row={(r) => {
        const m = r.models[f];
        return (
          <>
            <span className="range" style={{ left: `${at(m.low)}%`, width: `${at(m.high) - at(m.low)}%` }} />
            <Mark at={at(m.diff)} label={`${signed(m.diff)} points, 95% interval ${signed(m.low)} to ${signed(m.high)}`}>
              <span className="dot" style={{ background: "var(--model)" }} />
            </Mark>
          </>
        );
      }} />
  );
}
