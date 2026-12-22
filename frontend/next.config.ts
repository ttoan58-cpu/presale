import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  // Development only: in production Nginx sends /api to the backend directly.
  rewrites: async () => [
    { source: "/api/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/api/:path*` },
  ],
};

export default config;
