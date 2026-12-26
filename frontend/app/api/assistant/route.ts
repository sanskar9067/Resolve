import { NextRequest, NextResponse } from "next/server";

export async function POST(request: NextRequest) {
  const token = request.cookies.get("access_token")?.value;
  if (!token) return NextResponse.json({ detail: "Sign in again." }, { status: 401 });
  if (
    !request.headers.get("content-type")?.startsWith("application/json") ||
    request.headers.get("sec-fetch-site") === "cross-site"
  )
    return NextResponse.json({ detail: "Invalid request." }, { status: 403 });
  try {
    const base = process.env.BACKEND_URL || "http://127.0.0.1:8080";
    const response = await fetch(
      base + (request.nextUrl.searchParams.has("studio") ? "/assistant/studio" : "/assistant"),
      {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify(await request.json()),
        cache: "no-store",
        signal: AbortSignal.timeout(192000),
      },
    );
    return NextResponse.json(await response.json(), {
      status: response.status,
      headers: { "Cache-Control": "private, no-store", ...(response.headers.has("retry-after") ? { "Retry-After": response.headers.get("retry-after")! } : {}) },
    });
  } catch {
    return NextResponse.json(
      { detail: "The assistant couldn’t finish. Please try again." },
      { status: 503 },
    );
  }
}
