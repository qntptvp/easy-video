import type { Metadata } from "next";
import ThemeSync from "@/components/ThemeSync";
import { THEME_SCRIPT } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = {
  title: "easy-video",
  description: "Trình dựng video có agent hỗ trợ",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  // data-theme is set by THEME_SCRIPT before the first paint: the DOM wins on hydration
  return (
    <html lang="vi" data-theme="dark" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <ThemeSync />
        {children}
      </body>
    </html>
  );
}
