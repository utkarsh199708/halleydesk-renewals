# Deploy the demo to Google Cloud Run

The demo runs as one container. Its data is a SQLite file inside that container, so it must be exactly one instance (minimum 1 and maximum 1).

**Automatic deploys.** Once the service exists, `.github/workflows/deploy.yml` builds every push to `main` into an image in Artifact Registry and rolls it out to `hd-renewals`, the address the Halley Desk sign-in and status checker use. It changes only the image, so the flags, secrets and settings below stay as you set them. The steps below are for creating the service by hand the first time; use the name `hd-renewals` where they say `ria-renewals`, or set the repository variable `CLOUD_RUN_SERVICE`.

## Before you start

- A Google Cloud project with billing on, and the `gcloud` command signed in (`gcloud auth login`, then `gcloud config set project YOUR_PROJECT`).
- Turn on the services once:

  ```
  gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
  ```

- Three secrets in Secret Manager. Create each one once (you will be asked to type or paste the value, so it never appears in a file or in your command history):

  | Secret name | What it is |
  |---|---|
  | `ANTHROPIC_API_KEY` | Your Anthropic key. Without it the demo runs with the simulated assistant. |
  | `RENEWALS_SECRET` | A long random text that signs pay links and document links. |
  | `RENEWALS_ACCESS_CODE` | The code visitors type to open the demo. Required: the app will not start without it. |

  ```
  gcloud secrets create ANTHROPIC_API_KEY --data-file=-
  gcloud secrets create RENEWALS_SECRET --data-file=-
  gcloud secrets create RENEWALS_ACCESS_CODE --data-file=-
  ```

  Each command waits for you to type the value and press Ctrl+D (Ctrl+Z then Enter on Windows). The service account that runs Cloud Run needs the "Secret Manager Secret Accessor" role on all three.

## Deploy

Run this from the repository folder. It builds the image from the Dockerfile and starts one instance in Mumbai. Replace `https://RENEWALS_URL` after the first deploy (see the next section), or leave it out the first time.

```
gcloud run deploy ria-renewals --source . --region asia-south1 --allow-unauthenticated --min-instances 1 --max-instances 1 --cpu 1 --memory 512Mi --no-cpu-throttling --cpu-boost --set-secrets ANTHROPIC_API_KEY=ANTHROPIC_API_KEY:latest,RENEWALS_SECRET=RENEWALS_SECRET:latest,RENEWALS_ACCESS_CODE=RENEWALS_ACCESS_CODE:latest --set-env-vars RENEWALS_PUBLIC_BASE_URL=https://RENEWALS_URL
```

`--allow-unauthenticated` only lets the web reach the app. The app itself asks for the access code on every page except `/healthz`, the pay page and signed document links.

## Set the public address

Pay links and document links are built from `RENEWALS_PUBLIC_BASE_URL`. After the first deploy, copy the service address that `gcloud` prints (it looks like `https://ria-renewals-xxxxx-el.a.run.app`) and set it:

```
gcloud run services update ria-renewals --region asia-south1 --update-env-vars RENEWALS_PUBLIC_BASE_URL=https://ria-renewals-xxxxx-el.a.run.app
```

## Things to know

- **A restart re-seeds the data.** Anything done in the demo is lost when the instance restarts or a new version is deployed, and the demo starts again from the sample data. Press **Reset demo** on the console before a call.
- **The access code is required.** Share the address and the code together. Anyone without the code sees only the sign-in page. There is no second cookie-consent step in the app; the access-code page is the only gate (RR-191).
- Keep the instance count at one. Two instances would each have their own data and the demo would look broken.
- **Stay warm for buyers (RR-191).** `--min-instances 1` plus `--no-cpu-throttling` keeps one instance responsive after idle. Optionally run `python scripts/warmup_ping.py https://YOUR_ADDRESS` every few minutes from a scheduler so `/api/healthz` stays hot and reports `ready: true` with seeded counts.
- Check it is up: open `https://YOUR_ADDRESS/api/healthz` (Cloud Run's own front end answers `/healthz` with a Google 404). The JSON shows the assistant, channel, prices, payment, issuance and adapter modes, and whether the sample book is seeded.
- All data in the demo is made up. The product is a demo, not a live service.
