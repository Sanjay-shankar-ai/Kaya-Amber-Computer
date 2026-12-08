import type { NextConfig } from "next";

const backendBase = process.env.NEXT_PUBLIC_AMBER_API_URL || "http://127.0.0.1:8100";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    if (!backendBase.startsWith("http://") && !backendBase.startsWith("https://")) {
      return [];
    }
    return [
      {
        source: "/amber-api/:path*",
        destination: `${backendBase}/:path*`,
      },
    ];
  },
};

export default nextConfig;
