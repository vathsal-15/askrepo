import { getServerSession } from "next-auth";
import { authOptions } from "../../../lib/auth";
import { isIP } from "node:net";
import type { NextRequest } from "next/server";

type Context = { params: Promise<{ path: string[] }> };

export const maxDuration = 60;

const MAX_REQUEST_BYTES = 24 * 1024;

const routes = {
  GET: /^(?:workspace|health|repos|search|jobs\/\d+|repos\/\d+\/(?:files(?:\/(?:history|source))?|versions|releases|compare|freshness))$/,
  POST: /^(?:workspace|ask(?:\/stream)?|repos)$/,
  DELETE: /^repos\/\d+$/,
};

async function proxy(request: NextRequest, { params }: Context) {
  const path = (await params).path.join("/");
  const method = request.method as keyof typeof routes;
  if (!routes[method].test(path)) return Response.json({ detail: "Route not found" }, { status: 404 });
  const site = request.headers.get("sec-fetch-site");
  const origin = request.headers.get("origin");
  if (method !== "GET" && ((site && site !== "same-origin") ||
      (origin && ![ "https://" + request.headers.get("host"), "http://" + request.headers.get("host") ].includes(origin)))) {
    return Response.json({ detail: "Cross-site requests are not supported" }, { status: 403 });
  }

  const backend = process.env.BACKEND_URL || "http://localhost:8000";
  // A legacy API serves a global list at /repos. Never use it for account reads.
  const endpoint = method === "GET" && path === "repos" ? "account/repos" : path;
  const target = new URL("/" + endpoint + request.nextUrl.search, backend);
  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const token = process.env.ASKREPO_PROXY_TOKEN;
  if (token) headers.set("x-askrepo-proxy-token", token);
  const privateRoute = path !== "health";
  if (privateRoute) {
    if (!token || !process.env.NEXTAUTH_SECRET) {
      return Response.json({ detail: "Sign-in is not configured." }, { status: 503 });
    }
    const session = await getServerSession(authOptions);
    if (!session?.subject && path === "repos" && method === "GET") return Response.json([], { headers: { "Cache-Control": "private, no-store" } });
    if (!session?.subject) return Response.json({ detail: "Sign in to continue." }, { status: 401 });
    if (path === "workspace" && request.headers.get("x-workspace") !== session.subject) {
      return Response.json({ detail: "Account changed. Reload to continue." }, { status: 403 });
    }
    headers.set("x-askrepo-user", session.subject);
  }
  const vercelClient = request.headers.get("x-vercel-forwarded-for");
  if (process.env.VERCEL === "1" && token && vercelClient && isIP(vercelClient)) {
    headers.set("x-askrepo-client-ip", vercelClient);
  }
  const client = request.headers.get("x-askrepo-client-ip");
  if (process.env.TRUST_ASKREPO_PROXY === "true" && client && isIP(client)) {
    headers.set("x-forwarded-for", client);
  }

  let body: string | undefined;
  if (method === "POST") {
    const limit = path === "workspace" ? 3 * 1024 * 1024 : MAX_REQUEST_BYTES;
    if (Number(request.headers.get("content-length")) > limit) {
      return Response.json({ detail: "Request body is too large" }, { status: 413 });
    }
    body = await request.text();
    if (new TextEncoder().encode(body).length > limit) {
      return Response.json({ detail: "Request body is too large" }, { status: 413 });
    }
  }
  try {
    const upstream = await fetch(target, {
      method, headers, body, cache: "no-store", signal: request.signal, redirect: "error",
    });
    const responseHeaders = new Headers();
    for (const name of ["content-type", "cache-control", "retry-after", "x-accel-buffering"]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    if (privateRoute) responseHeaders.set("cache-control", "private, no-store");
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ detail: "AskRepo's API is temporarily unavailable." }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
export const DELETE = proxy;
