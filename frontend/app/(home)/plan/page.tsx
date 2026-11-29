import type { Metadata } from "next";

import PlanPanel from "@/components/PlanPanel";

export const metadata: Metadata = { title: "Kế hoạch · easy-video" };

export default function PlanPage() {
  return <PlanPanel />;
}
