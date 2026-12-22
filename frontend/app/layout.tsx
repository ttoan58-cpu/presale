import "@fontsource/be-vietnam-pro/400.css";
import "@fontsource/be-vietnam-pro/600.css";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "Presales Sizing", description: "Sizing hạ tầng có diễn giải và truy vết" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="vi">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
