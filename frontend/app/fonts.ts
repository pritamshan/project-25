import { Bungee, Chakra_Petch } from "next/font/google";

// Self-hosted by Next.js at build time; the browser never calls Google.
// Only the arena look uses them so far, so they are not preloaded on other pages.
export const displayFont = Bungee({
  weight: "400",
  subsets: ["latin"],
  variable: "--font-bungee",
  display: "swap",
  preload: false,
});

export const bodyFont = Chakra_Petch({
  weight: ["400", "700"],
  subsets: ["latin"],
  variable: "--font-chakra",
  display: "swap",
  preload: false,
});
