import type { Metadata } from "next";

import SetupWizard from "@/components/SetupWizard";

export const metadata: Metadata = { title: "Thiết lập · easy-video" };

export default function SetupPage() {
  return <SetupWizard />;
}
