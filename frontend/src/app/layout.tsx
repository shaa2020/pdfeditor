import type { Metadata } from "next";
import { Schibsted_Grotesk } from "next/font/google";
import { Providers } from "@/components/providers";
import "./globals.css";

const sans = Schibsted_Grotesk({ subsets: ["latin"], variable: "--font-schibsted", display: "swap" });

export const viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" as const, themeColor: "#18203a" };

export const metadata: Metadata = {
  title: { default: "DocuFlow", template: "%s | DocuFlow" },
  description: "Internal PDF and invoice management and bulk editing system",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={sans.variable} suppressHydrationWarning>
      <body className="min-h-screen font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
