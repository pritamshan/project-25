import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // By default Next.js writes AGENTS.md files and checks for upgrades over the network.
  agentRules: false,
  devIndicators: false,
  experimental: { agentUpgrade: false },
  turbopack: { rules: { "*.css": { loaders: ["@tailwindcss/turbopack"] } } },
};

export default nextConfig;
