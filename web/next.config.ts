import path from "node:path";
import type { NextConfig } from "next";

// Static files only: no server and no Python on the host.
const config: NextConfig = { output: "export", turbopack: { root: path.resolve(__dirname) } };

export default config;
