import type { NextAuthOptions } from "next-auth";
import GitHub from "next-auth/providers/github";
import Google from "next-auth/providers/google";

const env = process.env;
const providers: NextAuthOptions["providers"] = [];
if (env.GITHUB_ID && env.GITHUB_SECRET) {
  providers.push(GitHub({ clientId: env.GITHUB_ID, clientSecret: env.GITHUB_SECRET }));
}
if (env.GOOGLE_CLIENT_ID && env.GOOGLE_CLIENT_SECRET) {
  providers.push(Google({ clientId: env.GOOGLE_CLIENT_ID, clientSecret: env.GOOGLE_CLIENT_SECRET }));
}

export const authOptions: NextAuthOptions = {
  providers,
  pages: { signIn: "/login", error: "/login" },
  secret: env.NEXTAUTH_SECRET,
  session: { strategy: "jwt", maxAge: 7 * 86400 },
  callbacks: {
    async jwt({ token, account, profile }) {
      if (account) {
        token.sub = account.provider + ":" + account.providerAccountId;
        token.signedInAt = Date.now();
        token.firstName = (profile as { given_name?: string })?.given_name || token.name?.trim().split(/\s+/)[0];
        token.verifiedEmail = null;
        if (account.provider === "google" && (profile as { email_verified?: boolean })?.email_verified === true) {
          token.verifiedEmail = profile?.email?.trim().toLowerCase();
        }
        if (account.provider === "github" && account.access_token) {
          try {
            const response = await fetch("https://api.github.com/user/emails", {
              headers: { Authorization: "Bearer " + account.access_token },
              cache: "no-store", signal: AbortSignal.timeout(6000),
            });
            if (response.ok) {
              const emails: { primary: boolean; verified: boolean; email: string }[] = await response.json();
              token.verifiedEmail = emails.find(e => e.primary && e.verified)?.email.trim().toLowerCase();
            }
          } catch {
            // A provider outage should disable linking without preventing normal sign-in.
          }
        }
      }
      return token;
    },
    async session({ session, token }) {
      return { ...session, subject: token.sub, firstName: token.firstName,
        verifiedEmail: token.verifiedEmail || undefined };
    },
  },
};

declare module "next-auth" {
  interface Session { subject?: string; firstName?: string; verifiedEmail?: string }
}
