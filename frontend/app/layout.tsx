import "./globals.css";
import type { Metadata } from "next";
import { Providers } from "@/lib/providers";
import { NavBar } from "@/components/NavBar";
import { GuestBanner } from "@/components/GuestBanner";
import { WakeBanner } from "@/components/WakeBanner";

export const metadata: Metadata = {
  title: "OpenEval",
  description: "LLM evaluation & observability platform",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        {/* one request per family: Fontshare answers a combined request with the first family only */}
        <link rel="stylesheet" href="https://api.fontshare.com/v2/css?f[]=clash-display@500&display=swap" />
        <link rel="stylesheet" href="https://api.fontshare.com/v2/css?f[]=general-sans@400,500,600&display=swap" />
      </head>
      <body className="bg-ground text-ink min-h-screen">
        <Providers>
          <WakeBanner />
          <GuestBanner />
          <div className="lg:flex">
            <NavBar />
            <main className="mx-auto w-full min-w-0 max-w-6xl px-5 py-8 lg:px-10 lg:py-10">{children}</main>
          </div>
        </Providers>
      </body>
    </html>
  );
}
