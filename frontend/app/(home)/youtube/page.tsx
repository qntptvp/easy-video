import type { Metadata } from "next";

import YouTubePanel from "@/components/YouTubePanel";

export const metadata: Metadata = { title: "YouTube · easy-video" };

export default function YouTubePage() {
  return <YouTubePanel />;
}
