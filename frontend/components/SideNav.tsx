"use client";

import {
  CalendarDays,
  FolderOpen,
  Gauge,
  IdCard,
  PanelLeftClose,
  PanelLeftOpen,
  Sparkles,
  SquarePlay,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { api } from "@/lib/api";
import ThemePicker from "@/components/ThemePicker";
import IconButton from "@/components/ui/IconButton";

/** In the order of daily work: edit, plan, publish, ask, then the settings. */
export const PAGES = [
  { href: "/", label: "Project", icon: FolderOpen },
  { href: "/plan", label: "Kế hoạch", icon: CalendarDays },
  { href: "/youtube", label: "YouTube", icon: SquarePlay },
  { href: "/agent", label: "Trợ lý", icon: Sparkles },
  { href: "/profiles", label: "Hồ sơ", icon: IdCard },
  { href: "/system", label: "Hệ thống", icon: Gauge },
] as const;

const KEY = "easyvideo.sidenav.collapsed";
const EVENT = "easyvideo:sidenav";

function subscribe(cb: () => void): () => void {
  window.addEventListener(EVENT, cb);
  return () => window.removeEventListener(EVENT, cb);
}

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

const ALERT_POLL_MS = 5 * 60_000;

/** Profiles whose YouTube login ran out: their numbers and auto replies have stopped. */
function useYouTubeAlert(): string | null {
  const [alert, setAlert] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const check = async () => {
      const { data } = await api.GET("/api/youtube/alerts");
      if (live) setAlert(data?.length ? data.map((a) => `${a.profile_name}: ${a.message}`).join(" · ") : null);
    };
    void check();
    const t = window.setInterval(() => void check(), ALERT_POLL_MS);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, []);
  return alert;
}

export function isCurrent(href: string, path: string): boolean {
  return href === "/" ? path === "/" : path.startsWith(href);
}

/** The outer pages' navigation: a column on the left, collapsible to icons. */
export default function SideNav() {
  const path = usePathname();
  const collapsed = useSyncExternalStore(subscribe, readCollapsed, () => false);
  const ytAlert = useYouTubeAlert();
  const toggle = () => {
    try {
      window.localStorage.setItem(KEY, collapsed ? "0" : "1");
    } catch {
      // private mode: not remembered
    }
    window.dispatchEvent(new Event(EVENT));
  };
  return (
    <nav className="sidenav" data-collapsed={collapsed || undefined} aria-label="Trang">
      <div className="sidenav-brand">
        <span className="sidenav-name">easy-video</span>
        <IconButton
          icon={collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          label={collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên"}
          onClick={toggle}
        />
      </div>
      <ul>
        {PAGES.map(({ href, label, icon: Icon }) => {
          const alert = href === "/youtube" ? ytAlert : null;
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={isCurrent(href, path) ? "page" : undefined}
                title={alert ?? (collapsed ? label : undefined)}
              >
                <Icon size={16} aria-hidden />
                <span className="sidenav-label">{label}</span>
                {alert && (
                  <span className="sidenav-alert">
                    <span className="sr-only">: cần kết nối lại kênh</span>
                  </span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
      <div className="sidenav-foot">
        <ThemePicker />
      </div>
    </nav>
  );
}
