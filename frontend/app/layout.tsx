import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { AppProvider } from "@/lib/app-context";
import { SiteShell } from "@/components/site-shell";

const plusJakartaSans = localFont({
  src: [
    { path: "./fonts/plus_jakarta_sans_600.ttf", weight: "600", style: "normal" },
    { path: "./fonts/plus_jakarta_sans_700.ttf", weight: "700", style: "normal" },
    { path: "./fonts/plus_jakarta_sans_800.ttf", weight: "800", style: "normal" },
  ],
  variable: "--font-heading",
  display: "swap",
});

const dmSans = localFont({
  src: [
    { path: "./fonts/dm_sans_400.ttf", weight: "400", style: "normal" },
    { path: "./fonts/dm_sans_500.ttf", weight: "500", style: "normal" },
    { path: "./fonts/dm_sans_600.ttf", weight: "600", style: "normal" },
  ],
  variable: "--font-sans",
  display: "swap",
});

const ibmPlexMono = localFont({
  src: [
    { path: "./fonts/ibm_plex_mono_400.ttf", weight: "400", style: "normal" },
    { path: "./fonts/ibm_plex_mono_500.ttf", weight: "500", style: "normal" },
    { path: "./fonts/ibm_plex_mono_600.ttf", weight: "600", style: "normal" },
  ],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Amber Computer — Construction Procurement Intelligence",
  description:
    "A query-driven procurement agent for construction and data center teams. Verifies every source, drafts vendor outreach only for delayed items, and asks before anything irreversible.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${plusJakartaSans.variable} ${dmSans.variable} ${ibmPlexMono.variable}`}
    >
      <body className="bg-beige text-ink font-sans antialiased">
        <AppProvider>
          <SiteShell>{children}</SiteShell>
        </AppProvider>
      </body>
    </html>
  );
}
