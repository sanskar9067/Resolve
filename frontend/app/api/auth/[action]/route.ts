import { NextRequest, NextResponse } from "next/server";

const actions = ["signup", "verify-otp", "login", "logout"];

function error(detail: string, status: number) {
  return NextResponse.json({ detail }, { status });
}

function failure(status: number, detail: unknown, retry: unknown) {
  const message = typeof detail === "string" ? detail : "";
  if (status === 429) {
    const seconds = Math.ceil(Number(retry));
    const wait = seconds > 60 ? Math.ceil(seconds / 60) + " min" : seconds + " sec";
    return error(seconds > 0 ? "Too many attempts. Try again in " + wait + "." : "Too many attempts. Please wait and try again.", 429);
  }
  if (/invalid password|user not found|list index out of range/i.test(message)) {
    return error("Check your email and password and try again.", 400);
  }
  if (/invalid otp|int\(\).*NoneType/i.test(message)) {
    return error("That code is incorrect or expired. Try again or request a new code.", 400);
  }
  if (/already exists|duplicate key/i.test(message)) return error("This email is already registered.", 409);
  if (status === 503 && message === "Email delivery unavailable") return error("Unable to send email. Check the workspace mail settings.", 503);
  if (status === 401) return error("Your session expired. Please sign in again.", 401);
  if (status === 422 || status === 400) return error("Check your details and try again.", status);
  return error("We couldn’t complete your request. Please try again later.", 502);
}

export async function POST(request: NextRequest, context: { params: Promise<{ action: string }> }) {
  const { action } = await context.params;
  if (!actions.includes(action)) return error("Unknown action.", 404);
  if (!request.headers.get("content-type")?.startsWith("application/json") ||
      request.headers.get("sec-fetch-site") === "cross-site") return error("Invalid request.", 403);

  const token = request.cookies.get("access_token")?.value;
  const protectedAction = action === "logout";
  const body = await request.json().catch(() => null);
  if (!body || typeof body !== "object") return error("Invalid request.", 400);

  const signedOut = NextResponse.json({ signedOut: true });
  for (const key of ["access_token", "refresh_token", "account_email"]) signedOut.cookies.delete(key);
  if (protectedAction && !token) return signedOut;

  try {
    const base = process.env.BACKEND_URL || "http://127.0.0.1:8080";
    const response = await fetch(base + "/" + action, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(protectedAction ? { Authorization: "Bearer " + token } : {}),
      },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(action === "logout" ? 5000 : 20000),
    });
    if (action === "logout") return signedOut;
    const data = await response.json().catch(() => null);
    if (!response.ok) return failure(response.status, data?.detail, response.headers.get("retry-after"));
    if (!data) return error("Unexpected response. Please try again.", 502);

    if (action === "login") {
      if (!data.access_token) return error("Sign-in failed. Please try again.", 502);
      const result = NextResponse.json({ signedIn: true });
      const options = {
        httpOnly: true, secure: process.env.COOKIE_SECURE === "true",
        sameSite: "lax" as const, path: "/", maxAge: 3600,
      };
      result.cookies.set("access_token", data.access_token, options);
      return result;
    }
    return NextResponse.json({ message: data.message });
  } catch {
    if (action === "logout") return signedOut;
    return error("We couldn’t reach Resolve. Check your connection and try again.", 503);
  }
}
