import type { Metadata } from "next";

import AgentPanel from "@/components/AgentPanel";

export const metadata: Metadata = { title: "Trợ lý · easy-video" };

export default function AgentPage() {
  return <AgentPanel />;
}
