import type { Metadata } from "next";

import ProfilesPanel from "@/components/ProfilesPanel";

export const metadata: Metadata = { title: "Hồ sơ kênh · easy-video" };

export default function ProfilesPage() {
  return <ProfilesPanel />;
}
