# Resolve frontend

Use Docker Compose from the repository root for the complete app. For a separate Next.js development server run npm ci and npm run dev with Node.js 22 or later. Set BACKEND_URL for server-side auth and NEXT_PUBLIC_WS_URL for the browser socket in .env.local. Use the same hostname for the API and UI so the HttpOnly cookie is sent, and include the UI origin in the API ALLOWED_ORIGINS.

The landing page links to /login and /login?mode=signup. /workspace is the signed-in company workspace. /demo uses separate sample data in browser storage. Run npm run lint and npm run build for checks.
