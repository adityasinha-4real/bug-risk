import { DifferencePlot, PrecisionPlot } from "@/components/Plots";
import { pct, results as d, signed } from "@/lib";

export default function Results() {
  return (
    <>
      <h1>{d.wins === 0 ? "No model clearly beats ranking by size" : `${d.wins} of ${d.pairs} comparisons clearly beat ranking by size`}</h1>
      <p>
        If reviewers can look closely at only 10% of changes, how many of those turn out to need a later fix?
        We compare learned models with churn, which simply ranks by lines changed. Across {d.repos.length} repos
        and {d.models.length} models, {d.wins} of {d.pairs} comparisons are clearly better than churn
        and {d.losses} clearly worse.
      </p>

      <h2>Precision in the riskiest 10%</h2>
      <p className="sub">Development repos, mean over time-ordered folds. The model shown is {d.final}.</p>
      <div className="panel">
        <div className="legend">
          <span><i style={{ background: "var(--model)" }} />Model</span>
          <span><i style={{ background: "var(--churn)" }} />Churn</span>
          <span><i className="tick" />Base rate</span>
        </div>
        <PrecisionPlot />
      </div>

      <h2>Model minus churn, in percentage points</h2>
      <p className="sub">
        Bars are 95% intervals from resampling the test changes. They leave out luck in training and in the choice of
        repos. An interval that touches zero is not a clear difference.
      </p>
      <div className="panel"><DifferencePlot /></div>

      <h2>All models</h2>
      <div className="panel scroll">
        <table>
          <thead><tr><th scope="col">Repo</th><th scope="col">Base rate</th><th scope="col">Churn</th>
            {d.models.map((m) => <th scope="col" key={m}>{m}</th>)}</tr></thead>
          <tbody>
            {d.repos.map((r) => (
              <tr key={r.repo}><th scope="row">{r.slug}</th><td>{pct(r.base)}</td><td>{pct(r.churn)}</td>
                {d.models.map((m) => <td key={m}>{pct(r.models[m].p)}</td>)}</tr>
            ))}
            <tr className="mean"><th scope="row">Mean</th><td>{pct(d.mean.base)}</td><td>{pct(d.mean.churn)}</td>
              {d.models.map((m) => <td key={m}>{pct(d.mean.models[m])}</td>)}</tr>
          </tbody>
        </table>
      </div>
      <div className="panel scroll">
        <table>
          <thead><tr><th scope="col">Minus churn [95% interval]</th>{d.models.map((m) => <th scope="col" key={m}>{m}</th>)}</tr></thead>
          <tbody>{d.repos.map((r) => (
            <tr key={r.repo}><th scope="row">{r.slug}</th>{d.models.map((m) => {
              const x = r.models[m];
              return <td key={m}>{signed(x.diff)} [{signed(x.low)}, {signed(x.high)}]</td>;
            })}</tr>
          ))}</tbody>
        </table>
      </div>

      <h2>Holdout repos</h2>
      <p className="sub">Set aside for one run of the frozen model.</p>
      <div className="panel scroll">
        <table>
          <thead><tr><th scope="col">Repo (holdout)</th><th scope="col">Base rate</th><th scope="col">Churn</th><th scope="col">Model</th></tr></thead>
          <tbody>{d.holdout.map((h) => (
            <tr key={h.repo}><th scope="row">{h.repo}</th>
              {h.result ? <><td>{pct(h.result.base)}</td><td>{pct(h.result.churn)}</td><td>{pct(h.result.p)}</td></>
                : <td colSpan={3}>pending</td>}</tr>
          ))}</tbody>
        </table>
      </div>

      <h2>Limits</h2>
      <ul>
        <li>The labels come from an automatic method (SZZ). Whether they have been audited is in the status line at the top.</li>
        <li>SZZ favours big changes: more lines means more lines to blame. Part of churn&apos;s strength is this artefact.</li>
        <li>{pct(d.ghosts[0])} to {pct(d.ghosts[1])} of detected fixes per repo had no line to blame, so those bugs are missing.</li>
        <li>The model shown was picked on the same data it is reported on, so its result is optimistic.</li>
        <li>Rerunning one configuration moved its precision by up to {(100 * d.rerun_spread).toFixed(1)} points. Smaller gaps mean nothing.</li>
        <li>{d.n_configs} configurations were evaluated, and all of them are logged.</li>
      </ul>
    </>
  );
}
