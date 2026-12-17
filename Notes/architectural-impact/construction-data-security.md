# Construction data security

Audit of how drawings, inspection files, findings, and Procore access are protected, and the order to close the gaps. Construction records include sheet PDFs, specs, inspection reports, highlights, and anything written back to Procore.

## Findings

The product API does not require a signed-in user. Most routes depend only on a database session. Project, drawing, evidence, finding, inspection-run, and file routes check that an id exists, not that the caller belongs to that company. The markup header `X-Procore-User` is optional and is not a verified identity.

Procore writeback and token refresh take `user_id` from the query string and then use that person's stored connection. Access and refresh tokens are plaintext columns. OAuth `state` lives in process memory, and the callback puts `user_id` and `company_id` in the redirect URL.

Relative upload keys are kept under the upload directory, and new uploads get a random prefix. Writeback refuses a run that is not complete or that is not in the project in the URL. Request logs store method, path, and status, not the body. Inspection type and outcome are reduced to a fixed list before they are saved. CORS can be locked with `CORS_ALLOW_ORIGINS`.

Model replies are still stored as inspection results and findings. Document text is placed in the prompt, so text inside a PDF can steer the reply. A reply that matches a known word is saved. The insights API does not mark those rows as model output, and writeback can send them to Procore.

`/api/testing/masters` is mounted with no auth. `/docs` is on by default. `/health` reports which models are configured. `resolve_stored_file_path` opens an absolute key; public file routes use the checked helper, but index jobs use the absolute one. A failed idempotency row can be returned as a success on some routes, including writeback.

## Order of work

1. **Identity.** One dependency on every route except health and the OAuth callback. Resolve the user from a session or bearer token. Reject the request when that check fails. Do not accept identity from a header or query string the client can set.

2. **Tenancy.** After the user is known, require the project's company to be one the user belongs to. Apply that to project, drawing, rendition, evidence, finding, inspection run, markup, and file download. Writeback and token refresh use the signed-in connection only.

3. **Procore secrets.** Encrypt tokens at rest. Finish login in a short-lived server session instead of putting ids in the redirect URL. Store OAuth `state` with an expiry, not in process memory. Keep the row lock on refresh.

4. **Model output.** Keep the allow-lists. Store a source on every finding and inspection result: `model`, `human`, or `procore`. Do not present a model row as a confirmed QC result, and do not write it to Procore until a person accepts it. Treat document text as data in the prompt. Leave inspection placement disconnected so a model location cannot become an overlay.

5. **Surface area.** Do not mount the testing router in production. Turn off `/docs` outside local development. Keep `/health` to status only. Reject absolute storage keys unless the path is under a configured root. Do not return a cached body when an idempotency row is `failed`.

6. **Retention.** Keep drawings, specs, inspection reports, and Procore payloads in private storage, reached only through the checked routes. Delete the file when the drawing or evidence row is deleted. Log who read or exported a file, not the file bytes.
