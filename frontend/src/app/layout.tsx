import type { Metadata, Viewport } from "next";
import { Providers } from "@/components/providers";
import "./globals.css";

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  // The browser and status bar take the page's background colour, as in native iOS apps.
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6f7f9" },
    { media: "(prefers-color-scheme: dark)", color: "#10152a" },
  ],
};

export const metadata: Metadata = {
  title: { default: "DocuFlow", template: "%s | DocuFlow" },
  description: "Internal PDF and invoice management and bulk editing system",
  robots: { index: false, follow: false },
  applicationName: "DocuFlow",
  appleWebApp: { title: "DocuFlow", statusBarStyle: "default" },
  formatDetection: { telephone: false },
  icons: { icon: "/icon-192.png", apple: "/apple-touch-icon.png" },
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
