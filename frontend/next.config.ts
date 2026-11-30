import type { NextConfig } from "next";

// The UI is a client-rendered app that talks to the FastAPI backend (NEXT_PUBLIC_API_URL).
const nextConfig: NextConfig = {
  output: "standalone",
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
