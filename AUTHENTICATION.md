# AskRepo sign-in

Sign up at /signup or return at /login. Both use Google and GitHub OAuth. Signed-out visitors see the landing page. Each workspace starts with an empty repository list. Add a public repository to view it. Shared public indexes are reused internally. Existing unassigned indexes remain hidden. Adding a previously indexed repository restores access to your saved chats for that repository.

## Production setup

1. Create a [Google OAuth client](https://console.cloud.google.com/auth/clients) for a web application. Configure the audience and add test users if the app is in testing. Use https://askrepo-henna.vercel.app as the origin and the exact Google callback below as the authorized redirect URI.
2. Register a [GitHub OAuth App](https://github.com/settings/applications/new) with the same homepage and the GitHub callback below.
3. In Vercel, open AskRepo > Settings > Environment Variables. Add the following for Production. Keep all secrets server-side. Never use NEXT_PUBLIC_ for these settings.
4. Leave the existing BACKEND_URL and shared ASKREPO_PROXY_TOKEN in place. Render needs the same proxy token as Vercel. The backend creates user_workspaces during startup using the existing database connection.
5. Deploy both services after configuration. Test both providers in separate browser profiles. Confirm guests see an empty repository list, signed-out chat submissions are refused, and each account sees only its own chats. Sign into the same provider on another device to verify sync.

| Callback | Exact URL |
| --- | --- |
| Google | https://askrepo-henna.vercel.app/api/auth/callback/google |
| GitHub | https://askrepo-henna.vercel.app/api/auth/callback/github |

| Vercel variable | Value |
| --- | --- |
| NEXTAUTH_URL | https://askrepo-henna.vercel.app |
| NEXTAUTH_SECRET | A separate, randomly generated secret. Generate locally with the command below. |
| GOOGLE_CLIENT_ID | Google web client ID |
| GOOGLE_CLIENT_SECRET | Google web client secret |
| GITHUB_ID | GitHub OAuth App client ID |
| GITHUB_SECRET | GitHub OAuth App client secret |

Generate one secret per run. Keep the result private.

    node -e "console.log(require('node:crypto').randomBytes(32).toString('base64url'))"

## Local Compose setup

Copy .env.example to .env. Set the variables above using http://localhost:3000 as the origin and NEXTAUTH_URL. Register separate development clients with the same callback paths under that origin. Generate a separate ASKREPO_PROXY_TOKEN using the same command. Rebuild the containers and renew the anonymous frontend node_modules volume when upgrading an existing development installation. Keep the named PostgreSQL volume.

Removing a repository in the UI removes it from the current workspace and clears that workspace's chats for it. Other accounts retain their own access.

## Storage and identity

To share chats, open the greeting in the header and connect the other provider once. Both providers must verify the same address (GitHub uses the primary email). Complete the second sign-in within ten minutes. Existing chats and pins are combined in one transaction. Future sign-ins use the paired provider IDs, so a change of email cannot grant access to a new provider identity. There is no self-service unlink option. The signed session lasts up to seven days between renewals. Auth.js verifies the session in Next.js. The proxy discards browser identity headers and supplies its own verified user ID to FastAPI using the shared server token.

Chats and pins sync after edits and reload on focus. Each account has a 3 MiB snapshot limit. A conflicting update is rejected. Copy any unsaved text before reloading. Old browser-only chats remain in local storage and are not automatically associated with an account. Database retention applies to cloud chats. Back up important data before any free database expires.

## Local checks

From frontend run npm run build followed by node test-auth.cjs. The smoke test uses temporary credentials and a mock upstream. From backend run python -m pytest with the backend dependencies, pytest and httpx installed. The workspace test uses a simulated database. Verify real OAuth callbacks and PostgreSQL sync separately before launch.
