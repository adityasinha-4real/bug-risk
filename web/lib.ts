import changesFile from "./data/changes.json";
import resultsFile from "./data/results.json";

export type ModelResult = { p: number; diff: number; low: number; high: number; verdict: string };
export type RepoResult = {
  repo: string; slug: string; base: number; churn: number; models: Record<string, ModelResult>;
};
export type Change = {
  repo: string; sha: string; title: string; percentile: number; reasons: string[];
  date: string; compared_with: number; url: string;
};

export const results = resultsFile as unknown as {
  status: string; final: string; models: string[]; pairs: number; wins: number; losses: number;
  n_configs: number; rerun_spread: number; ghosts: [number, number]; repos: RepoResult[];
  mean: { base: number; churn: number; models: Record<string, number> };
  holdout: { repo: string; result: { base: number; churn: number; p: number } | null }[];
};
export const changes = changesFile as { status: string; latest: number; repos: string[]; changes: Change[] };

export const pct = (x: number) => `${(100 * x).toFixed(1)}%`;
export const signed = (x: number) => {
  const v = Math.round(1000 * x) / 10;
  return `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(1)}`;
};
