import { randomUUID } from "node:crypto";
import { decode, encode, getToken } from "next-auth/jwt";
import { NextRequest, NextResponse } from "next/server";

const cookie = "askrepo-connect";
const ttl = 600;

export async function POST(req: NextRequest) {
  const secret = process.env.NEXTAUTH_SECRET;
  const proxy = process.env.ASKREPO_PROXY_TOKEN;
  const fail = (error: string, status = 403) => NextResponse.json({ error }, { status });
  if (!secret || !proxy) return fail("Account linking is not configured.", 503);
  if (req.headers.get("origin") !== process.env.NEXTAUTH_URL?.replace(/\/$/, "") ||
      req.headers.get("content-type") !== "application/json") return fail("Invalid request.");
  const session = await getToken({ req, secret });
  if (!session?.sub || !session.verifiedEmail) return fail("Sign in again with a verified primary email.");
  const body = await req.json().catch(() => null);
  const key = secret + ":account-link";
  if (body?.action === "begin") {
    if (body.subject !== session.sub) return fail("Account changed. Refresh and try again.");
    const nonce = randomUUID();
    const ticket = await encode({ secret: key, maxAge: ttl, token: {
      sub: session.sub, email: session.verifiedEmail as string, nonce, started: Date.now(),
    } });
    const response = NextResponse.json({ nonce });
    response.cookies.set(cookie, ticket, {
      httpOnly: true, secure: process.env.NEXTAUTH_URL?.startsWith("https://"),
      sameSite: "lax", path: "/api/connect", maxAge: ttl,
    });
    return response;
  }
  const ticket = await decode({ secret: key, token: req.cookies.get(cookie)?.value }).catch(() => null);
  if (!ticket?.sub || !ticket.nonce || ticket.nonce !== body?.nonce ||
      typeof session.signedInAt !== "number" || session.signedInAt < Number(ticket.started) ||
      session.sub.split(":")[0] === ticket.sub.split(":")[0]) {
    return fail("Connection expired. Start again from your account.");
  }
  if (ticket.email !== session.verifiedEmail) return fail("The verified emails differ. Your chats are still separate.");
  const upstream = await fetch(new URL("/connect", process.env.BACKEND_URL || "http://localhost:8000"), {
    method: "POST", cache: "no-store", redirect: "error",
    headers: { "x-askrepo-proxy-token": proxy, "x-askrepo-user": session.sub, "x-askrepo-partner": ticket.sub },
  });
  if (!upstream.ok) {
    const detail = await upstream.json().catch(() => null);
    return fail(detail?.detail || "Could not connect accounts. Try again.", upstream.status);
  }
  const response = NextResponse.json({ linked: true });
  response.cookies.set(cookie, "", { path: "/api/connect", maxAge: 0 });
  return response;
}
