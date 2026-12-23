"use client";
import { useState } from "react";
import { changes } from "@/lib";

export default function ChangeList() {
  const [repo, setRepo] = useState(changes.repos[0]);
  return (
    <>
      <label>Repo
        <select value={repo} onChange={(e) => setRepo(e.target.value)}>
          {changes.repos.map((r) => <option key={r}>{r}</option>)}
        </select>
      </label>
      <ol className="changes">
        {changes.changes.filter((c) => c.repo === repo).map((c) => (
          <li key={c.sha}>
            <div>
              <div className="score">{c.percentile}%</div>
              <div className="meter" aria-hidden><i style={{ width: `${c.percentile}%` }} /></div>
            </div>
            <div>
              <h3><a href={c.url}>{c.title}</a></h3>
              <div className="sub">{c.sha.slice(0, 10)}, landed {c.date}. Ranked against {c.compared_with} earlier changes.</div>
              {c.reasons.length > 0
                ? <ul>{c.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                : <div className="sub">Nothing raises the score.</div>}
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}
