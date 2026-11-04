import type { Metadata } from "next";
import Header from "@/components/Header";
import { bodyFont, displayFont } from "./fonts";
import "./globals.css";
// Scoped to elements marked data-theme="arena" (home and history so far); other pages are unaffected.
import "./arena.css";

export const metadata: Metadata = {
  title: "25 — seven-agent arena",
  description: "Seven competitors. Six battles. One champion.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${displayFont.variable} ${bodyFont.variable}`}>
      <body>
        <Header />
        <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
      </body>
    </html>
  );
}
