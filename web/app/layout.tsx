import type { Metadata } from "next";
import Nav from "@/components/Nav";
import { results } from "@/lib";
import "./globals.css";

export const metadata: Metadata = {
  title: "bugrisk",
  description: "Ranks pull requests by how likely they are to need a later fix, compared with ranking by size.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Nav />
        <div className="status" role="note"><div className="wrap"><strong>Status:</strong> {results.status}.</div></div>
        <main className="wrap">{children}</main>
      </body>
    </html>
  );
}
