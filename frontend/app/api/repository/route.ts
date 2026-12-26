import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const token = request.cookies.get("access_token")?.value;
  if (!token) return NextResponse.json({ detail: "Sign in again." }, { status: 401 });
  const query = request.nextUrl.searchParams;
  const id = query.get("id") || "";
  if (!/^[1-9][0-9]{0,9}$/.test(id) || Number(id) > 2147483647)
    return NextResponse.json({ detail: "Invalid repository." }, { status: 400 });
  const base = process.env.BACKEND_URL || "http://127.0.0.1:8080";
  const url = new URL(base + "/repositories/" + id + "/contents");
  url.searchParams.set("path", query.get("path") || "");
  if (query.get("refresh") === "1") url.searchParams.set("refresh", "true");
  try {
    const result = await fetch(url, {
      headers: { Authorization: "Bearer " + token },
      cache: "no-store",
      signal: AbortSignal.timeout(11500),
    });
    return NextResponse.json(await result.json(), {
      status: result.status,
      headers: { "Cache-Control": "private, no-store" },
    });
  } catch {
    return NextResponse.json({ detail: "Repository service unavailable." }, { status: 503 });
  }
}
