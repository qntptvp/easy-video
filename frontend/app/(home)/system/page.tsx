import type { Metadata } from "next";

import SystemPanel from "@/components/SystemPanel";

export const metadata: Metadata = { title: "Hệ thống · easy-video" };

export default function SystemPage() {
  return <SystemPanel />;
}
