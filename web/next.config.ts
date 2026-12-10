import path from "node:path";
import type { NextConfig } from "next";

const apiOrigin = (process.env.VERICLAIM_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

const config: NextConfig = {
  turbopack: { root: path.resolve(__dirname, "..") },
  // The API caps a 10 MB photo, a 5 MB estimate, a 5 MB voice note, and multipart metadata separately.
  experimental: { proxyClientMaxBodySize: "22mb" },
  async rewrites() {
    return [{ source: "/api/:path*", destination: apiOrigin + "/api/:path*" }];
  },
};

export default config;
