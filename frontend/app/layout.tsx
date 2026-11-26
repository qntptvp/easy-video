import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "easy-video",
  description: "Trình dựng video có agent hỗ trợ",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="vi">
      <body>{children}</body>
    </html>
  );
}
