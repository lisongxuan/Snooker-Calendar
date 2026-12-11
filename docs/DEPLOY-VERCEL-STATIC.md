# Static publishing to Vercel via GitHub Actions (no ICP)

This is the C deployment model: the legacy API/data stay on the mainland
server; **GitHub Actions** is the publisher because it can reach both the
public legacy API and Vercel. Vercel serves only static files at request time.

```text
old API / snapshot
       │  (GitHub Actions pulls; no server -> Vercel network needed)
       ▼
GitHub Actions: import -> build -> vercel deploy
       │
       ▼
https://snookercalendar.arkady14.site
```

The server never calls Vercel. The Vercel token lives in **GitHub Secrets**,
not on the server.

## Required GitHub repository settings

`Settings -> Secrets and variables -> Actions`:

| Name | Kind | Value |
| --- | --- | --- |
| `VERCEL_TOKEN` | Secret | Vercel access token, scoped to the team |
| `VERCEL_SCOPE` | Secret or Variable | team slug (or personal username) |
| `VERCEL_PROJECT` | Secret or Variable | Vercel project slug |
| `VITE_UMAMI_SCRIPT_SRC` | Secret or Variable (optional) | Existing Umami tracker script URL |
| `VITE_UMAMI_SCRIPT_DATA` | Secret or Variable (optional) | Existing Umami website ID |

Set both Umami values to enable analytics in `--frontend new` builds. Reuse the
website ID from the legacy frontend to continue the same reporting history.
The build reads both values from its environment and writes them into the
generated HTML. Set them in GitHub Actions for Vercel publishing or export
them before starting a local or server build.

The workflow uses `secrets.VERCEL_*`; if you prefer repository variables,
change the workflow `env:` lines to `${{ vars.VERCEL_... }}`.

Vercel project:

- reuse the existing `.site` project;
- disconnect Git auto-deploy if you want Actions to be the only publisher;
- Deployment Protection: Preview must be public for calendar clients;
- Framework Preset: Other; no Vercel build is required.

## Workflow

`.github/workflows/publish-vercel.yml`

- Manual run: `workflow_dispatch`, default **preview**;
- Scheduled production publishing runs at **02:17, 08:30, and 19:13 Asia/Shanghai**.
  The UTC cron times avoid the start of the hour, when GitHub may delay or drop scheduled runs.
- Pulls the latest snapshot via `almanac import-production` from
  `https://snookerapis.arkady14.fun`;
- Builds with `--frontend new --base-url https://snookercalendar.arkady14.site`;
- Copies `deploy/vercel.json` into `dist/`;
- Deploys `dist/` with Vercel CLI.
- Saves the validated JSON under **Artifacts** in each run for 14 days, including when deployment fails after validation.

To verify automatic publishing, look for a `schedule` run in the `publish-vercel`
workflow on `main`. Check the run's snapshot artifact and confirm that the live
`/health.json` shows a newer `generated_at` after the deployment succeeds.

Manual preview:

```text
GitHub -> Actions -> publish-vercel -> Run workflow -> mode=preview
```

Production after the preview passes:

```text
Run workflow -> mode=production
```

The scheduled run also uses production. The previous Vercel deployment remains
available for rollback.

## Failure modes

- If GitHub's runner cannot reach `snookerapis.arkady14.fun`, the import step
  fails; no Vercel deployment happens. Use a GitHub Release artifact produced by
  the server as a fallback.
- If `VERCEL_TOKEN`/scope/project is missing or wrong, the deploy step fails;
  the previous deployment remains live.
- Vercel has no mainland PoP; this model does not fix mainland latency or
  blocking. It only removes the server-to-Vercel network dependency.
