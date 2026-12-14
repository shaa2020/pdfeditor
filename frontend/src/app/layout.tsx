import type { Metadata } from "next";
import { Providers } from "@/components/providers";
import "./globals.css";

export const viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" as const, themeColor: "#18203a" };

export const metadata: Metadata = {
  title: { default: "DocuFlow", template: "%s | DocuFlow" },
  description: "Internal PDF and invoice management and bulk editing system",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
