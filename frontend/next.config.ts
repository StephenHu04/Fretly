import type { NextConfig } from "next";

// A static site (decision 038): `next build` writes plain HTML, CSS and JS to
// out/, which any static host can serve. Cache Components and Partial
// Prefetching don't work with static exports yet, so they stay off.
const nextConfig: NextConfig = {
  output: "export",
};

export default nextConfig;
