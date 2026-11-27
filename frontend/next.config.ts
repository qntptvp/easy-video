import type { NextConfig } from "next";

// Local single-user tool: everything is fetched client-side from the FastAPI backend
// (NEXT_PUBLIC_API_URL), so no prerendering/caching features are needed.
// devIndicators off: the badge covered the timeline's track headers; errors still show.
const nextConfig: NextConfig = { devIndicators: false };

export default nextConfig;
