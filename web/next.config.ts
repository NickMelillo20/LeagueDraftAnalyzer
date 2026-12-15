import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // A self-contained server (server.js plus only the files it needs) for the Docker image.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  images: {
    // Champion portraits come from Riot's Data Dragon CDN. Only this host and path are
    // allowed, so the image optimizer can't be used to fetch arbitrary URLs.
    remotePatterns: [new URL("https://ddragon.leagueoflegends.com/cdn/**")],
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
