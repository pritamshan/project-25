"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { api, usePolled } from "@/lib/api";

// Home and history have the arena look (app/arena.css); the other pages keep the plain one until they are redesigned.
const PLAIN = {
  bar: "border-b border-gray-200 bg-white",
  inner: "mx-auto flex max-w-6xl flex-wrap items-center gap-6 px-4 py-3",
  wordmark: "text-2xl font-black tracking-tight",
  nav: "flex gap-4 text-sm",
  link: "hover:text-accent",
  chip: "ml-auto rounded-full px-3 py-1 text-xs font-semibold",
  mock: "bg-amber-100 text-amber-900",
  live: "bg-green-100 text-green-900",
  error: "bg-red-100 text-red-800",
};
const ARENA = {
  bar: "arena-bar",
  inner: "arena-bar-inner",
  wordmark: "arena-wordmark",
  nav: "arena-nav",
  link: "",
  chip: "arena-chip",
  mock: "",
  live: "",
  error: "",
};

export default function Header() {
  const { data: config, error } = usePolled("config", api.getConfig, () => false);
  const path = usePathname();
  const arena = path === "/" || path === "/runs";
  const look = arena ? ARENA : PLAIN;

  // The whole document takes the arena ground, so tall pages and the scroll bounce stay dark.
  useEffect(() => {
    if (arena) document.documentElement.dataset.theme = "arena";
    else delete document.documentElement.dataset.theme;
  }, [arena]);

  return (
    <header className={look.bar} data-theme={arena ? "arena" : undefined}>
      <div className={look.inner}>
        <Link href="/" className={look.wordmark} aria-label="25, new arena">25</Link>
        <nav className={look.nav}>
          <Link href="/" className={look.link} aria-current={path === "/" ? "page" : undefined}>New arena</Link>
          <Link href="/runs" className={look.link} aria-current={path === "/runs" ? "page" : undefined}>History</Link>
        </nav>
        {config?.mode === "mock" && (
          <span role="status" data-state="mock" className={`${look.chip} ${look.mock}`}>
            Mock mode: replies are fixtures, no real model is called
          </span>
        )}
        {config?.mode === "live" && (
          <span role="status" data-state="live" className={`${look.chip} ${look.live}`}>
            Live: {config.models[0]} on OpenRouter
          </span>
        )}
        {error && (
          <span role="status" data-state="error" className={`${look.chip} ${look.error}`}>
            Backend not reachable on port 8025
          </span>
        )}
      </div>
    </header>
  );
}
