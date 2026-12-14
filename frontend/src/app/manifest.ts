import type { MetadataRoute } from "next";

/** Lets people add DocuFlow to their home screen and open it full-screen, like a native app. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "DocuFlow",
    short_name: "DocuFlow",
    description: "Invoices and PDF documents for your business",
    start_url: "/",
    scope: "/",
    display: "standalone",
    orientation: "portrait",
    background_color: "#f6f7f9",
    theme_color: "#f6f7f9",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
