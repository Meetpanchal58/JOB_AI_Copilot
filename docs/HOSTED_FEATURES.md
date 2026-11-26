# Features on the hosted dashboard

The Cloud Run dashboard shows the job feed to anyone you grant access through IAP. Resume tailoring can also run
there once you switch it on. Auto Apply stays in the local app. The last section explains why and what hosting it
would take.

| Feature | Hosted dashboard | Local app |
| --- | --- | --- |
| Job feed, filters, job descriptions | Yes | Yes |
| Tailor resume (Technical Skills only) and download the PDF | Yes, after the setup below | Yes |
| Auto Apply, application tracker, saved answers, profile settings | No | Yes |

## Turn on resume tailoring

Tailoring follows the same rules as the local app. It changes only the Technical Skills section, every added
skill needs evidence from your resume, and the file is named `<Name>_<Company>_<DA|BA|DS>.pdf`. The service keeps
nothing between requests: it builds the PDF, returns it to your browser and deletes it.

### What it needs

| Need | Where it lives | Why |
| --- | --- | --- |
| Your base resume (`base_resume.json`, same file the local app uses) | Secret Manager secret `job-ai-base-resume`, mounted as a file | Personal data stays encrypted and readable only by the dashboard's service account |
| Optional applicant profile (`private/applicant_profile.json` from the local app) | Secret Manager secret `job-ai-applicant-profile` | Carries your approved extra skills and whether the LLM may be used |
| Optional LLM key | Secret Manager secret `job-ai-llm-key`, passed as `OPENAI_API_KEY` | Better skill matching. Without it, tailoring uses the built-in skills list |
| Database | None to set up. A small cache in the container's `/tmp`, rebuilt after restarts | Tailoring stores nothing that must survive |
| Memory | 1 GiB (was 512 MiB) | PDF rendering |

### Steps

Run these in Google Cloud Shell from your checkout, as the same user who ran `scripts/setup_cloud_run.sh`.

1. Deploy this version of the code (push to `main` if the Cloud Build trigger is connected, or run the manual
   release command in [CLOUD_RUN.md](CLOUD_RUN.md#4-roll-out-code-updates)).
2. Upload your base resume JSON to Cloud Shell (**More → Upload**). Keep it out of the repository.
3. Without an LLM:

   ```bash
   export PROJECT_ID=your-gcp-project-id REGION=us-central1
   bash scripts/enable_hosted_tailoring.sh "$PROJECT_ID" "$REGION" ~/base_resume.json
   ```

   With an LLM (any OpenAI-compatible endpoint). The script asks for the key without showing it:

   ```bash
   export LLM_MODEL=your-model-name         # the model name your provider gives you
   export LLM_BASE_URL=                     # leave empty for OpenAI, or e.g. https://openrouter.ai/api/v1
   bash scripts/enable_hosted_tailoring.sh "$PROJECT_ID" "$REGION" ~/base_resume.json ~/applicant_profile.json
   ```

4. Delete the uploaded files from Cloud Shell: `rm ~/base_resume.json ~/applicant_profile.json`.
5. Reload the dashboard. Each job with a saved description now has a **Tailor resume** button that shows the
   skills added and removed and a download button for the PDF.

The script does the following, if you prefer to run it by hand:

```bash
gcloud services enable secretmanager.googleapis.com --project "$PROJECT_ID"
gcloud secrets create job-ai-base-resume --project "$PROJECT_ID" --replication-policy automatic
gcloud secrets versions add job-ai-base-resume --project "$PROJECT_ID" --data-file ~/base_resume.json
gcloud secrets add-iam-policy-binding job-ai-base-resume --project "$PROJECT_ID" \
  --member "serviceAccount:job-copilot-run@$PROJECT_ID.iam.gserviceaccount.com" --role roles/secretmanager.secretAccessor
gcloud run services update job-ai-copilot --project "$PROJECT_ID" --region "$REGION" --memory 1Gi --cpu-boost --timeout 120 \
  --update-env-vars HOSTED_TAILORING=true,HOSTED_RESUME_FILE=/secrets/resume/base_resume.json \
  --update-secrets /secrets/resume/base_resume.json=job-ai-base-resume:latest
```

### Updating or switching off

- New resume: run the script again with the new file. It adds a secret version and starts a new revision.
- Switch off: `gcloud run services update job-ai-copilot --project "$PROJECT_ID" --region "$REGION" --update-env-vars HOSTED_TAILORING=false`.
- Later code releases keep these settings, because Cloud Build only swaps the image (and keeps startup CPU boost on).
- If a release fails with "container failed to start and listen on the port", the new revision was too slow to start. Startup CPU boost (`--cpu-boost`) fixes that; it is set by the scripts and by every release.

### Privacy and cost

- Your resume, profile and key are stored only in Secret Manager. Only the dashboard's service account can read
  them, and IAP still decides who can open the page. Anyone you give IAP access can tailor and download your resume.
- With an LLM, the job description and your skills, experience and project text go to your LLM provider. Your
  name and contact details are not sent. Set `allow_llm_processing` to `false` in the profile to never call it.
- Secret Manager and the extra memory cost little at this usage. The service still scales to zero when unused.

## Auto Apply: why it stays local

Auto Apply opens each company's portal in a real browser. You sign in there yourself, solve any CAPTCHA or OTP,
and approve the filled form before anything is submitted. That design is what makes it safe, and it depends on
you seeing and controlling that browser. On Cloud Run the browser runs on a Google server with no screen.

Hosting it would take all of the following:

| Requirement | What it involves |
| --- | --- |
| A browser you can see from the cloud | A remote desktop or browser-streaming setup (for example noVNC) added to the container, so you can sign in and approve |
| A bigger, always-on instance | Chromium in the image, 2 to 4 GiB of memory, a minimum of 1 instance with CPU always allocated, and maximum 1 instance so the browser session stays put. Billed around the clock, unlike the dashboard |
| Durable storage | Applications, saved answers and workflow checkpoints use SQLite today. They would need Cloud SQL plus code changes (the LangGraph checkpointer and SQLite settings), and screenshots and generated resumes would need a bucket |
| Long workflows | An application can run up to 30 minutes and pause for your input. Cloud Run can restart instances, so recovery would need testing against that |
| Security changes | The local app refuses any non-loopback address and checks a per-session token (`backend/config.py`, `backend/security/local_guard.py`). Both would be replaced with IAP identity checks |
| Your portal sign-ins in the cloud | The browser profile would hold signed-in sessions for every portal you use |
| Portal blocking | Workday and other portals block Google Cloud addresses more often than a home connection, so applications may fail more |

The practical alternative: keep running the local app, and use **Open in local app** on the hosted dashboard to jump
to a job there. To reach it from your phone, a private tunnel such as Tailscale to your own computer works
without moving any data to the cloud.
