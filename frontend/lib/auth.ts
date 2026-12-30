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
  secret: env.NEXTAUTH_SECRET,
  session: { strategy: "jwt", maxAge: 7 * 86400 },
  callbacks: {
    async jwt({ token, account }) {
      if (account) token.sub = account.provider + ":" + account.providerAccountId;
      return token;
    },
    async session({ session, token }) {
      return { ...session, subject: token.sub };
    },
  },
};

declare module "next-auth" {
  interface Session { subject?: string }
}
