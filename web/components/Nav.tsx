"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

export default function Nav() {
  const path = usePathname();
  const item = (href: string, text: string) => (
    <Link href={href} aria-current={path === href ? "page" : undefined}>{text}</Link>
  );
  return (
    <header>
      <nav className="wrap" style={{ display: "flex" }}>
        <strong>bugrisk</strong>
        {item("/", "Results")}
        {item("/changes", "Scored changes")}
      </nav>
    </header>
  );
}
