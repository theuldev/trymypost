# TryMyPost Autofill (browser extension)

Fills job-application forms from your TryMyPost candidate profile. It talks to
the TryMyPost API over HTTPS with your account's access token — there is no
desktop app, Native Messaging host or local pipe any more.

## Load it (development)

1. Run the API and web app: `.\scripts\dev.ps1` from the repository root
   (API on `http://localhost:8000`, web app on `http://localhost:5173`).
2. Open `chrome://extensions` (or `brave://extensions`), enable **Developer
   mode** and choose **Load unpacked**, then select this `extension/` folder.
3. Click the TryMyPost icon on a job-application page. The first time, the
   panel asks you to sign in: enter the **server** address
   (`http://localhost:8000` for local testing), your e-mail and password.
4. Fill in your **Candidate profile** in the web app, then use **Atualizar
   perfil** in the panel and **Identificar campos** on the application page.

## How it works

- Sign-in calls `POST /api/v1/auth/login`; the returned token is kept in
  `chrome.storage.local` (extension-private, never sent to web pages).
- The profile, resume chunks and AI answer suggestions are fetched with
  `GET /api/v1/candidate-profile`, `GET /api/v1/candidate-profile/resume`
  and `POST /api/v1/autofill/suggestions`, always with
  `Authorization: Bearer <token>` and no cookies.
- A `401` from the server signs the extension out and clears the cached
  profile. **Sair** in the panel does the same.
- The server address must be `https://…` (plain `http://` is accepted only for
  `localhost`/`127.0.0.1`). Requests are made from the background service
  worker using host permissions, so the API does not need to allow the
  extension in CORS.

## Notes

- `manifest.json` keeps a development `key`, which gives the unpacked
  extension a stable ID. Replace it with the publisher key before publishing
  to a store.
- Page access (`http://*/*`, `https://*/*`) is required to read and fill
  application forms on arbitrary employer sites; only the fields you select
  in the panel are changed.
