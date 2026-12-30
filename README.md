# AskRepo

Ask questions about the code and history of a public GitHub repository. AskRepo indexes the repository, streams answers with links to its sources, and lets you explore file changes and find contributors.

![AskRepo workspace with three indexed repositories](docs/workspace.png)

## Run locally

1. Install Docker with the Compose plugin.
2. Follow [Sign-in setup](AUTHENTICATION.md), copy `.env.example` to `.env` and set `GEMINI_API_KEY`. Set `GITHUB_TOKEN` for a larger GitHub API allowance. Give the token only the access needed to read public repositories.
3. Start the services.

   ```sh
   docker compose up --build -d
   docker compose exec -T backend python -m app.seed_demo
   ```

4. Open [AskRepo on localhost](http://localhost:3000). Select a demo or submit a public GitHub repository URL. Indexing shows a stage-based percentage and exact counts for files scanned and source chunks processed. API documentation is available at [localhost:8000/docs](http://localhost:8000/docs).

The first index or question can take longer while the service downloads its embedding model. PostgreSQL stores the indexes in the Compose volume. PostgreSQL stores private chats per sign-in provider and account. Public indexes are shared. Each repository can have multiple chats. AskRepo uses up to four recent turns and up to five pinned items from the current chat.

AskRepo opens on the welcome screen. Open the Repositories drawer to add a repository or choose one you already indexed.

- The **bin icon** beside the Repositories heading deletes the current chat in your account after confirmation.
- **Remove repository** in the row options menu deletes the selected repository’s AskRepo index, past indexing jobs, cached answers, and your chats for it. You can index it again from GitHub. This control is available to the configured local administrator.

Use **Chats** to switch, search, rename, or delete threads. Add a note above the composer, pin an answer from its header, or pin a file from **File history** or a source preview. Click a citation to see the indexed excerpt and open its GitHub location.

**Compare** accepts commit SHAs, branches, and release tags. It lists changed files and lets you ask about the GitHub diff. **Index details** shows the indexed branch, commit, and time. **Check for updates** compares the indexed commit with GitHub's current default branch and offers reindexing when they differ.

## Try the demo

| Repository | What to try |
| --- | --- |
| `pallets/markupsafe` | Ask “What does the escape function do?” and open a cited function or commit. |
| `octocat/Hello-World` | Ask “Who contributes the most?” to see commit counts with example commits. |
| `octocat/Spoon-Knife` | Open **File history**, search for `README.md`, and select a file. |

In MarkupSafe’s File History, select `src/markupsafe/__init__.py` and choose **Ask about this file** or **Find contributors**. The app carries the selected path into the question filters. You can also type a full relative path, a filename, or a line reference in chat. For an index created before text-file coverage was added, select **Reindex repository**.

[Two-minute demo recording](docs/demo.mp4) · [Cited answer screenshot](docs/cited-answer.png) · [File History screenshot](docs/file-history.png)

## Architecture

```mermaid
flowchart LR
    Browser --> Next["Next.js workspace"]
    Next --> API["FastAPI"]
    API --> DB[("PostgreSQL and pgvector<br/>Indexes, jobs, cache")]
    API --> Embed["Local embedding model"]
    API --> Gemini["Gemini"]
    DB --> Worker["Indexing worker"]
    Worker --> GitHub["GitHub API and Git"]
    Worker --> Embed
    Worker --> DB
```

The worker fetches history and discussion metadata, parses supported code, and commits each refreshed index in one transaction. Retrieval combines vector search, Postgres full-text search, and exact PR or issue IDs. The API validates citation numbers against retrieved sources. Expert Finder ranks contributors from stored Git commits and runs without Gemini.

## Release scope

- Index public GitHub repositories from their default branch with up to 5,000 commits. The current default branch index covers tracked text files across languages, including config files and nested docs. Binary files, empty files, and files larger than 2 MiB are counted in the indexing summary. GitHub result pages and discussion comments are sampled.
- Search code, documentation, commits, PRs, and issues. Filter by source type, author, date, or file path. File History covers indexed changes to the selected path and shows rename entries when available.
- Provide account-specific chat history, context-aware follow-ups, formatted answers with citations, and commit-based contributor counts. Private repositories and automatic refreshes are outside this release.
- Send questions, recent chat context, and retrieved public source snippets to Gemini for question answering. Indexing uses Git to read repository data without checking out or running its code.

## Evaluation

The [MarkupSafe evaluation set](backend/app/eval_questions.json) checks 36 questions for answer keywords, routing, citation integrity, expected sources, filters, and appropriate refusals. [Recorded results](backend/app/eval_results.json) include the indexed commit SHA and per-question results.

The recorded run passed **36 of 36** checks with 0 request errors. Mean latency for uncached searches was 7.1 seconds in this run.

After indexing MarkupSafe, rerun the evaluation from the project directory with Python 3.11 or newer and your local ASKREPO_PROXY_TOKEN exported in the shell.

```sh
python backend/app/evaluate.py --min-pass 0.9
```

The evaluator also reports cache hits and the mean latency of uncached search answers. API logs report per-question latency, Gemini calls, and token counts when Gemini reports them. Set `GEMINI_PRICES` to a JSON mapping from model IDs to `[input USD per million tokens, output USD per million tokens]` to log cost estimates for reported usage.

## Deploy with Docker Compose

1. Copy `.env.example` to `.env.production`. Set a strong `POSTGRES_PASSWORD`, update `DATABASE_URL` to match, and set `GEMINI_API_KEY`. The PostgreSQL hostname in the URL is `db`. URL-encode the password if it contains reserved URL characters.
2. Point a DNS record at the host and set `ASKREPO_SITE_ADDRESS` to that hostname. Caddy serves HTTPS on the configured hostname through ports 80 and 443. For a localhost smoke test set `ASKREPO_SITE_ADDRESS=:80`, `ASKREPO_BIND_ADDRESS=127.0.0.1`, and use free host ports.
3. Build and start the production stack, then seed the demos.

   ```sh
   docker compose --env-file .env.production -f compose.prod.yml -p askrepo-prod up --build -d
   docker compose --env-file .env.production -f compose.prod.yml -p askrepo-prod exec -T backend python -m app.seed_demo
   ```

4. Open the configured site and check `/api/health`. Only Caddy publishes host ports. The frontend forwards the client address from Caddy so request limits apply per client. `QUESTION_RATE_LIMIT` and `INDEX_RATE_LIMIT` set requests per minute.

## Deploy on Vercel and Render

1. Push the project source to a Git repository that you can connect to both hosts. Keep local environment files out of Git.
2. In Render, create a Blueprint from the repository. The root render.yaml creates one free Docker web service and a free internal PostgreSQL database in Singapore. The service runs indexing alongside the API, uses text and exact-match retrieval, and accepts repositories with up to 250 commits. Free Render Postgres expires after 30 days. The web service can take about a minute to wake after inactivity. Enter GEMINI_API_KEY and GITHUB_TOKEN in the Render setup. Public GitHub API requests can run with an empty token, with a lower request allowance.
3. In Vercel, import the same repository, select Next.js, and set the Root Directory to frontend. Set BACKEND_URL to the HTTPS URL of the Render API. Copy ASKREPO_PROXY_TOKEN from the Render API environment into Vercel as a server-side variable with the same name. Deploy the frontend.
4. Open /api/health on the Vercel URL and confirm the database is healthy. Add a small public repository and verify indexing and a streamed answer.

Configure [Google and GitHub sign-in](AUTHENTICATION.md) before deploying. Chats and pins sync through PostgreSQL.
