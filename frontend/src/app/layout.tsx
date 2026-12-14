import type { Metadata, Viewport } from "next";
import { Hanken_Grotesk, Instrument_Serif } from "next/font/google";
import type { ReactNode } from "react";

import { QueryProvider } from "@/lib/query/provider";
import { SessionProvider } from "@/lib/session/session-provider";
import { ToastProvider } from "@/components/ui/toast";

import "./globals.css";

// next/font downloads both files at build time and serves them from this origin,
// so the built page never asks googleapis.com or gstatic.com for anything.
const instrumentSerif = Instrument_Serif({
  subsets: ["latin"],
  weight: "400",
  style: ["normal", "italic"],
  display: "swap",
  variable: "--font-instrument-serif",
});

const hankenGrotesk = Hanken_Grotesk({
  subsets: ["latin"],
  weight: ["400", "600"],
  display: "swap",
  variable: "--font-hanken-grotesk",
});

export const metadata: Metadata = {
  title: {
    default: "R Matrix",
    template: "%s · R Matrix",
  },
  description:
    "A private AI command center for your documents, conversations, memory and projects, running on your own machine.",
  applicationName: "R Matrix",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#E7E0CB",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="en-IN"
      className={`${instrumentSerif.variable} ${hankenGrotesk.variable}`}
    >
      <body>
        <QueryProvider>
          <SessionProvider>
            <ToastProvider>{children}</ToastProvider>
          </SessionProvider>
        </QueryProvider>
      </body>
    </html>
  );
}
