import { isIP } from "node:net";
import type { NextRequest } from "next/server";

type Context = { params: Promise<{ path: string[] }> };

export const maxDuration = 60;

const MAX_REQUEST_BYTES = 24 * 1024;

const routes = {
  GET: /^(?:health|repos|search|jobs\/\d+|repos\/\d+\/(?:files(?:\/(?:history|source))?|versions|releases|compare|freshness))$/,
  POST: /^(?:ask(?:\/stream)?|repos)$/,
  DELETE: /^repos\/\d+$/,
};

async function proxy(request: NextRequest, { params }: Context) {
  const path = (await params).path.join("/");
  const method = request.method as keyof typeof routes;
  if (!routes[method].test(path)) return Response.json({ detail: "Route not found" }, { status: 404 });
  if (method !== "GET" && request.headers.get("sec-fetch-site") === "cross-site") {
    return Response.json({ detail: "Cross-site requests are not supported" }, { status: 403 });
  }

  const backend = process.env.BACKEND_URL || "http://localhost:8000";
  const target = new URL("/" + path + request.nextUrl.search, backend);
  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const token = process.env.ASKREPO_PROXY_TOKEN;
  if (token) headers.set("x-askrepo-proxy-token", token);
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
    if (Number(request.headers.get("content-length")) > MAX_REQUEST_BYTES) {
      return Response.json({ detail: "Request body is too large" }, { status: 413 });
    }
    body = await request.text();
    if (new TextEncoder().encode(body).length > MAX_REQUEST_BYTES) {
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
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ detail: "AskRepo's API is temporarily unavailable." }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
export const DELETE = proxy;
