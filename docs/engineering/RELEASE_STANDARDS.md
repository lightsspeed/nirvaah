# Release Standards — Nirvaah

How versions, image tags and the registry are managed. Every release follows
this; nothing here is optional.

---

## 1. Version lines

There are **two independent version lines**. Do not synchronise them by accident.

| Line | Source of truth | Consumed by |
|---|---|---|
| Frontend | `frontend/package.json` → `version`; mirrored by the repo-root `VERSION` file | `FRONTEND_TAG` in the prod overlay, the footer (`__APP_VERSION__`) |
| API + backup | `APP_VERSION` passed to the build/deploy (currently `1.4.6`) | `GET /api/version`, image labels |

Rules:

- A **UI-only release** bumps `frontend/package.json`, `frontend/package-lock.json`
  and `VERSION`. `APP_VERSION` stays where it is.
- An **API release** moves the API line; the frontend tag does not have to move.
- A published version is never reused. Re-tagging an existing version hides the
  fact that the bits changed; always bump.
- `VERSION` is a mirror for humans and CI, not a second source of truth. If it
  drifts from `package.json`, the file is wrong.

## 2. Image tags

Each release publishes exactly **two tags per image**:

| Tag | Example | Kind | Purpose |
|---|---|---|---|
| `<version>` | `1.4.11` | immutable in practice | what every deployment pins |
| `<minor>` | `1.4` | moving alias | newest patch on the minor line |

**There is no `latest` tag, and one must not be added back.** A mutable alias
hides which build is running, invites unpinned pulls, and nothing in this repo
consumes it: `deploy.ps1` pins an exact `FRONTEND_TAG`/`APP_VERSION`, and
`docker-compose.yml` defaults to a version, not an alias.

`release.sh` pushes each tag explicitly rather than `docker push --all-tags`, so
a stray local tag can never reach the registry.

Images carry OCI labels (`revision`, `created`, `version`, `source`) filled from
the checkout being built. A build is only releasable from a clean commit, and
the label must match `git rev-parse HEAD`.

## 3. Retention — keep N and N-1

For every repository:

- **Keep** the current release (**N**), the previous release (**N-1**), and the
  moving `<minor>` alias.
- **Delete** everything from **N-2** downwards, on Docker Hub *and* locally.

N-1 is the rollback window. Older builds are not kept; they are rebuilt from the
matching git commit if ever needed.

Never delete a tag that production is running. Check the server's tag first:

```bash
ssh -i ~/.ssh/nirvaah-app.pem ubuntu@<host> \
  "grep -E 'FRONTEND_TAG|APP_VERSION' /opt/nirvaah/.env"
```

Current state at the time of writing:

| Repo | Keep |
|---|---|
| `lightsspeed/nirvaah-frontend` | `1.4.11`, `1.4.10`, `1.4` |
| `lightsspeed/nirvaah-backend` | `1.4.6`, `1.4.5`, `1.4` |
| `lightsspeed/nirvaah-backup` | `1.4.6`, `1.4.5`, `1.4` |

## 4. Pruning the registry

Tag deletion is permanent; a deleted tag cannot be restored, only rebuilt. Do it
only after the new release is verified live (section 6).

Docker Hub's v2 API requires a JWT, not the basic-auth pair `docker login` stores
for the registry. The token is a PAT with read/write/delete scope.

```powershell
# 1. Credentials from Docker Desktop's credential store (never printed).
$cred = ('https://index.docker.io/v1/' | docker-credential-desktop get) | ConvertFrom-Json
$body = @{ username = $cred.Username; password = $cred.Secret } | ConvertTo-Json
$tok = (Invoke-RestMethod 'https://hub.docker.com/v2/users/login/' -Method Post `
    -Body $body -ContentType 'application/json').token
$headers = @{ Authorization = "Bearer $tok" }

# 2. Keep set for the repo. N and N-1 only, plus the minor alias.
$repo = 'nirvaah-frontend'
$keep = @('1.4.11', '1.4.10', '1.4')

# 3. Collect every tag (the API pages at 100).
$tags = @(); $url = "https://hub.docker.com/v2/repositories/lightsspeed/$repo/tags?page_size=100"
while ($url) { $page = Invoke-RestMethod $url; $tags += $page.results.name; $url = $page.next }

# 4. DRY RUN — read this list before deleting.
$doomed = $tags | Where-Object { $keep -notcontains $_ }
$doomed

# 5. Delete only after the dry run is correct.
foreach ($t in $doomed) {
  Invoke-WebRequest "https://hub.docker.com/v2/repositories/lightsspeed/$repo/tags/$t/" `
    -Method Delete -Headers $headers -UseBasicParsing | Out-Null
}
```

Verify afterwards:

```powershell
(Invoke-RestMethod "https://hub.docker.com/v2/repositories/lightsspeed/$repo/tags?page_size=100").results.name
```

Deleting a tag by hand in the Docker Hub UI achieves the same thing; the API is
only faster and less error-prone across many tags.

## 5. Release runbook — frontend-only

This is the common case: UI/behaviour changes that do not touch the API.

1. **Bump** `frontend/package.json` and `frontend/package-lock.json` (both
   `version` fields) and the repo-root `VERSION`.
2. **Build and lint**: `npm run build`, `npx eslint src` (no new errors).
3. **Commit and push** the source with the version bump, so the image labels can
   point at a real commit.
4. **Build the image** from that commit:

   ```powershell
   $env:APP_VERSION  = '1.4.11'
   $env:GIT_REVISION = (git rev-parse HEAD)
   $env:BUILD_DATE   = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
   docker compose build frontend
   ```

5. **Tag and push** the exact version and the minor line:

   ```powershell
   docker tag lightsspeed/nirvaah-frontend:1.4.11 lightsspeed/nirvaah-frontend:1.4
   docker push lightsspeed/nirvaah-frontend:1.4.11
   docker push lightsspeed/nirvaah-frontend:1.4
   ```

6. **Deploy**, pinning both lines:

   ```powershell
   ./deploy/deploy.ps1 -AppVersion 1.4.6 -FrontendTag 1.4.11
   ```

7. **Verify** from the outside, not from the build log:

   - `https://<host>/api/health` returns `status: ok`
   - the served `index.html` references the new asset hashes
   - the served JS contains the new version string
   - the specific change is present in the served CSS/JS (grep for its rule)

8. **Prune** N-2 (section 4) — only now that the release is live and verified.

## 6. Release runbook — full stack

When the API changes as well, `release.sh` builds all three images with one
version and pushes the two tags:

```bash
./release.sh 1.4.7            # explicit version
./release.sh                  # version from frontend/package.json
NAMESPACE=myorg ./release.sh  # different account/org
SKIP_PUSH=1 ./release.sh      # build + tag only
```

Then deploy with `-AppVersion <version> -FrontendTag <version>` and follow the
same verify and prune steps. Schema migrations are **not** applied at container
start (see the README); run them deliberately.

## 7. Local images

- Keep N and N-1 locally as well; remove older tags with `docker rmi`.
- `docker image prune` is for dangling layers only. Never prune volumes to save
  space — the database and backups live there.
- Any local `latest` tag is a leftover; remove it.

## 8. Rollback

1. Redeploy N-1 with `deploy.ps1` and the previous `-FrontendTag` / `-AppVersion`.
   Both images are still in the registry, so this is a pull and a restart.
2. Older than N-1 is not in the registry by design. Check out the matching
   commit, rebuild with the same version string, and deploy that; the OCI labels
   will show which commit is running.

## 9. Release checklist

- [ ] Version bumped where it belongs (frontend, API, or both)
- [ ] `VERSION` matches `frontend/package.json`
- [ ] Build passes; lint adds no new errors
- [ ] Source committed and pushed; image `revision` label equals `HEAD`
- [ ] Image pushed under `<version>` and `<minor>`; **no `latest`**
- [ ] Deployed with pinned tags; `/api/health` is ok
- [ ] New asset hashes and version string confirmed on the live host
- [ ] N-2 pruned on the registry and locally, N-1 retained
