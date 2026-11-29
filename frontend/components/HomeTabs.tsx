"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  { href: "/", label: "Project" },
  { href: "/profiles", label: "Hồ sơ" },
  { href: "/system", label: "Hệ thống" },
  { href: "/agent", label: "Trợ lý" },
  { href: "/plan", label: "Kế hoạch" },
  { href: "/youtube", label: "YouTube" },
] as const;

/** Tabs of the outer pages; each tab is its own URL, so the editor can link to /system. */
export default function HomeTabs() {
  const path = usePathname();
  return (
    <nav className="home-tabs" aria-label="Trang">
      {TABS.map((t) => {
        const current = t.href === "/" ? path === "/" : path.startsWith(t.href);
        return (
          <Link key={t.href} href={t.href} aria-current={current ? "page" : undefined}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
