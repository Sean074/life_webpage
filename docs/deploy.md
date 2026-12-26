# Deployment Guide

## Deployment Options

- **[Dokploy on Hostinger](#dokploy-on-hostinger-ubuntu-2404)** ← current/primary
- [Hetzner VPS (legacy systemd)](#hetzner-vps-legacy)

---

## Dokploy on Hostinger (Ubuntu 24.04)

Dokploy is a self-hosted PaaS that manages Docker containers, reverse proxying (Traefik), and SSL automatically. The app runs from the `Dockerfile` at the repo root.

### Prerequisites

- Hostinger VPS running Ubuntu 24.04 with root SSH access
- A domain with an A record pointed at the VPS IP
- Git repository accessible (GitHub, GitLab, etc.)

---

> **Where the UI is (confirmed 31 Oct 2026):** this site is managed by **Dokploy Cloud** at **https://app.dokploy.com** (sign in with the **GitHub** button, account `Sean074`), which treats the Hostinger VPS as a *remote server*. The project, Environment tab, Logs, Terminal and Deploy button are all there. The GitHub App that triggers deploys is `Dokploy-2026-05-30-vxbvnw` and its webhook points at `app.dokploy.com`.
>
> There is also a leftover self-hosted Dokploy on `http://<server-ip>:3000` from the first install in April 2026. It has **no projects** and does nothing. Do not look for the app there.

### 1. Connect the VPS to Dokploy Cloud

In https://app.dokploy.com: **Servers → Add Server**, give it the VPS IP and root SSH key, then run the **Setup Server** action. That installs Docker Swarm, the `dokploy-network` and Traefik on the VPS. No Dokploy control plane runs on the VPS itself.

---

### 2. Create the Application in Dokploy

In the Dokploy Cloud UI (https://app.dokploy.com):

1. **Projects → New Project** → create a project (e.g. `life`)
2. **Add Service → Application**
3. **Source:** connect your Git provider and select this repo
4. **Build type:** Dockerfile (auto-detected from repo root)
5. **Port:** `8000`

---

### 3. Set Environment Variables

In the application's **Environment** tab, add:

```
SECRET_KEY=<generate with: python3 -c "import secrets; print(secrets.token_hex(32))">
HTTPS_ONLY=true
APP_TIMEZONE=America/Los_Angeles
```

`APP_TIMEZONE` is the IANA zone that decides what "today" means on `/today`; the container clock is UTC. A misspelled name silently falls back to UTC, so after changing it, open `/today` after 4 pm Pacific (midnight UTC) and check it still shows the current date.

With `HTTPS_ONLY=true` the app refuses to start if `SECRET_KEY` is unset, empty, or still the dev default. If the container exits immediately after a deploy, check the Logs tab for `SECRET_KEY is unset`.

---

### 4. Configure Persistent Storage

The `data/` directory holds the SQLite databases and uploaded images. It must persist across deploys.

In the application's **Mounts** tab, add a volume mount:

| Host path | Container path |
|-----------|---------------|
| `/var/lib/dokploy/volumes/life-data` | `/app/data` |

Create the directory on the VPS before first deploy:

```bash
ssh root@<server-ip> "mkdir -p /var/lib/dokploy/volumes/life-data/images"
```

---

### 5. Configure Domain and SSL

In the application's **Domains** tab:

1. Add your domain (e.g. `yourdomain.com`)
2. Enable **HTTPS** — Dokploy provisions Let's Encrypt automatically via Traefik

---

### 6. Deploy

Click **Deploy** in the Dokploy Cloud UI, or merge to `main`: the GitHub App deploys a merge within about two minutes.

**The test suite gates every deploy.** The Dockerfile is multi-stage: a `test` stage installs `requirements-dev.txt` and runs `pytest`, and the `runtime` stage copies a marker file out of it. If any test fails, the image build fails, Dokploy records the deployment as failed, and the previously running container is left untouched. The failing assertion is in the build log under the application's **Deployments** tab. The shipped image contains no test dependencies.

---

### 7. Initialise the Database and Create Your Admin User

After the first successful deploy, open the application's **Terminal** tab in Dokploy Cloud and run:

```bash
# Run migrations
bash scripts/init_db.sh

# Create admin user
python scripts/create_user.py --username <name> --role admin
```

---

### 8. Upload Existing Data (first deploy only)

The `data/` directory is gitignored. Copy your local databases and images to the persistent volume on the VPS:

```bash
rsync -avz --progress data/ root@<server-ip>:/var/lib/dokploy/volumes/life-data/
```

---

### 9. Schedule the Nightly Backup

SSH into the VPS as root and run the setup script:

```bash
ssh root@<server-ip>
bash /path/to/repo/scripts/setup_cron.sh
```

Or copy-paste the one-liner directly:

```bash
(crontab -l 2>/dev/null; echo "0 2 * * * docker exec \$(docker ps -q -f name=life) bash /app/scripts/backup.sh >> /var/log/life-backup.log 2>&1") | crontab -
```

Verify it was installed: `crontab -l`

Then do a manual dry-run to confirm the script works before waiting 24 hours:

```bash
docker exec $(docker ps -q -f name=life) bash /app/scripts/backup.sh
ls /var/lib/dokploy/volumes/life-data/backups/
```

A dated directory should appear. After 24 hours a second directory confirms the cron is running.

---

### Ongoing Operations

All UI references below mean **https://app.dokploy.com**.

| Task | How |
|------|-----|
| Deploy new code | Merge to `main` (auto-deploy), or click **Deploy** in UI |
| Check env vars from the server | `docker service inspect life-life-crtzvp --format '{{range .Spec.TaskTemplate.ContainerSpec.Env}}{{println .}}{{end}}' \| awk -F= '{print $1, length($2), "chars"}'` (names and lengths only) |
| View logs | Dokploy UI → application → **Logs** tab |
| Restart app | Dokploy UI → application → **Restart** |
| Add a user | Dokploy UI → application → **Terminal** → `python scripts/create_user.py --username X --role user` |
| Manual backup | `docker exec $(docker ps -q -f name=life) bash /app/scripts/backup.sh` |
| Check uptime | UptimeRobot dashboard (https://dashboard.uptimerobot.com) |

### Uptime monitoring

An UptimeRobot monitor (free plan, set up 9 Dec 2026) requests `https://<domain>/healthz` every 5 minutes and emails an alert when it fails and again when it recovers. `/healthz` opens the database read-only and runs a query, so it reports down when either the app or the database is broken. It answers `HEAD` as well as `GET`, because UptimeRobot's free plan probes with `HEAD`; without that every check came back `405 Method Not Allowed` and the monitor showed the site as down. The UptimeRobot account is separate from the site: nothing is installed on the server and no script is added to any page.

An alert during a deploy is normal only if it clears within one or two checks. If it stays down, look at the Dokploy **Logs** tab first.

---

### Blog posts

Posts are stored in `/app/data/posts/` on the data volume (`/var/lib/dokploy/volumes/life-data/posts/` on the host), so posts written or edited on the site survive redeploys. The posts in git (`content/posts/`) are a seed: the app copies them into `data/posts/` once, when that directory does not exist yet, and never again.

Images added in the post editor are stored in `/app/data/blog-images/` on the same volume and served from `/blog-media/`. Deleting a post or removing an image from its text does not delete the image file.

To add a post from a file instead of the site, copy it onto the volume:

```bash
scp my-post.md root@<server-ip>:/var/lib/dokploy/volumes/life-data/posts/
```

---

### Backups

Nightly backups run via `scripts/backup.sh`, which uses the SQLite online backup API (`sqlite3 .backup`) — safe while the database is being written. **Never use plain `cp` on a live SQLite file.**

Each backup is written to a dated directory inside the data volume:
```
/var/lib/dokploy/volumes/life-data/backups/YYYY-MM-DD/
  app.db
  posts/        # blog posts (Markdown files)
  blog-images/  # images embedded in blog posts
```

Gallery images (`data/images/`) are **not** in the dated backups; they are only covered by a full `rsync` of the data volume.

Backups older than 7 days are pruned automatically.

#### Setting up the nightly cron on the VPS

SSH into the VPS as root and open the crontab:

```bash
ssh root@<server-ip>
crontab -e
```

Add this line:

```
0 2 * * * docker exec $(docker ps -q -f name=life) bash /app/scripts/backup.sh >> /var/log/life-backup.log 2>&1
```

This runs at 02:00 nightly. `docker ps -q -f name=life` resolves the current container ID by name — it survives redeployments. Logs accumulate at `/var/log/life-backup.log` on the host.

#### Offsite backup to the Mac mini

The nightly backups above sit on the same disk as the live data, so they do not survive losing the VPS. `scripts/backup_pull.sh` runs on the Mac mini each day and pulls the whole data volume over SSH into dated snapshots:

```
~/Backups/life/
  latest -> snapshots/YYYY-MM-DD     # newest snapshot that passed its checks
  snapshots/YYYY-MM-DD/
    images/ posts/ blog-images/ ...  # the live files, including gallery images
    backups/YYYY-MM-DD/app.db        # the database copies made by backup.sh
```

- Unchanged files are hard-linked to the previous snapshot, so each snapshot is complete but only changes use disk space.
- The live `app.db` is deliberately not copied (copying a SQLite file mid-write can corrupt the copy). The database comes from the nightly `backups/<date>/app.db`, so **the VPS cron above must be running**. The pull fails if the newest database copy is more than 2 days old or fails `PRAGMA integrity_check`.
- Kept: the newest 30 snapshots, plus the first snapshot of each of the last 12 months.
- The snapshots hold the financial data unencrypted. Keep FileVault on.

**Install (once, on the Mac mini):**

1. Create a dedicated SSH key with no passphrase (the job runs unattended) and authorise it on the VPS:
   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/life_backup -N "" -C "life-backup"
   ssh-copy-id -i ~/.ssh/life_backup.pub root@<server-ip>
   ```
2. Copy the script and the schedule into place (from a checkout of this repo):
   ```bash
   mkdir -p ~/bin ~/.config ~/Library/LaunchAgents
   cp scripts/backup_pull.sh ~/bin/life-backup-pull.sh && chmod +x ~/bin/life-backup-pull.sh
   cp scripts/com.life.backup-pull.plist ~/Library/LaunchAgents/
   ```
3. Write the settings file `~/.config/life-backup.env` (never commit it; it names the server):
   ```bash
   LIFE_BACKUP_SOURCE="root@<server-ip>:/var/lib/dokploy/volumes/life-data/"
   LIFE_BACKUP_SSH_KEY="$HOME/.ssh/life_backup"
   # HEARTBEAT_URL="https://..."   # optional: fetched only after a fully successful run
   ```
4. Run it once by hand and read the output. The first run copies everything; later runs are quick.
   ```bash
   ~/bin/life-backup-pull.sh
   ls ~/Backups/life/latest/
   ```
5. Schedule it (daily at 04:30 local time; a sleeping Mac runs it on wake):
   ```bash
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.life.backup-pull.plist
   ```

The job is a LaunchAgent, so it only runs while that user is logged in on the Mac mini. Output goes to `~/Library/Logs/life-backup.log`. Every failure exits non-zero and skips the heartbeat, so point a heartbeat monitor at `HEARTBEAT_URL` to be told when a night is missed. To run the job on demand: `launchctl kickstart gui/$(id -u)/com.life.backup-pull`.

#### Restoring from a backup

1. Identify the backup date to restore from: `ls /var/lib/dokploy/volumes/life-data/backups/`
2. Restore the database through SQLite, inside the container:
   ```bash
   docker exec <container-id> sqlite3 /app/data/app.db ".restore '/app/data/backups/YYYY-MM-DD/app.db'"
   ```
   **Do not `cp` a backup over `app.db` while the app is running.** The database uses WAL mode, so a leftover `app.db-wal` can hide the restored data without any error (reproduced in the 26 Dec 2026 drill).

   To restore blog posts as well:
   ```bash
   docker exec <container-id> cp -R /app/data/backups/YYYY-MM-DD/posts/. /app/data/posts/
   ```
3. Restart the container: Dokploy UI → application → **Restart**

#### Rebuilding from the Mac mini snapshot (VPS lost)

Everything on the volume except the live `app.db` is in the snapshot; the database comes from its newest dated copy. On a machine that can reach the Mac mini:

```bash
rsync -a mac-mini:Backups/life/latest/ restore/
cp "restore/backups/$(ls restore/backups | sort | tail -1)/app.db" restore/app.db
```

`cp` is safe here because `restore/` is a new directory with no running app. To check it locally, build the image and run it with `-v "$(pwd)/restore:/app/data"` and a new `SECRET_KEY`. To restore a new server, follow the first-deploy steps, copy `restore/` to the new volume before the first **Deploy**, and skip `create_user.py` (users are in the database).

Not in Git or the snapshots, so set these again by hand: the Dokploy environment (`SECRET_KEY`, `HTTPS_ONLY=true`, `APP_TIMEZONE`), the domain and DNS record, the nightly cron, and the Mac mini's SSH key and `LIFE_BACKUP_SOURCE`. A new `SECRET_KEY` only signs everyone out; passwords and 2FA are stored in the database.

**Local drill, 26 Dec 2026:** a fresh clone, the latest snapshot and an uncached image build (105 tests) took 2 min 18 s. Row counts, pages, gallery images and blog images all checked out. A full rebuild on a new VPS has not been tested.

---

### Local Docker Testing

Before pushing, verify the container works locally. The build runs the test suite, so a red test stops here too:

```bash
docker build -t life .
docker run -p 8000:8000 -v $(pwd)/data:/app/data --env-file .env life
```

Visit `http://localhost:8000`. `.dockerignore` keeps `data/`, `.env` and `.venv` out of the build context.

---

## Hetzner VPS (legacy)

Traditional deploy: rsync + systemd + nginx + certbot. No Docker required.

### Prerequisites

- Hetzner account, CX22 server (Ubuntu 24.04), SSH key added
- Domain A record pointed at server IP

### 1. Provision and set up the server

```bash
scp scripts/server_setup.sh root@<server-ip>:~/
ssh root@<server-ip> "bash ~/server_setup.sh"
```

### 2. Deploy and configure

```bash
bash scripts/deploy.sh <server-ip>

ssh app@<server-ip>
nano /home/app/life/.env   # set SECRET_KEY
sudo systemctl restart life
```

### 3. HTTPS

```bash
ssh root@<server-ip>
certbot --nginx -d yourdomain.com
```

### 4. Database init and user creation

```bash
ssh app@<server-ip>
cd /home/app/life && source .venv/bin/activate
bash scripts/init_db.sh
python scripts/create_user.py --username <name> --role admin
```

### 5. Upload data

```bash
rsync -avz --progress data/ app@<server-ip>:/home/app/life/data/
```

### Ongoing Operations

| Task | Command |
|------|---------|
| Deploy new code | `bash scripts/deploy.sh <server-ip>` |
| View logs | `ssh root@<server-ip> journalctl -u life -f` |
| Restart app | `ssh root@<server-ip> systemctl restart life` |
| Add a user | `ssh app@<server-ip> "cd /home/app/life && source .venv/bin/activate && python scripts/create_user.py --username X --role user"` |
| Backup databases | `rsync -avz app@<server-ip>:/home/app/life/data/ ./data-backup/` |

Config file locations: nginx at `/etc/nginx/sites-available/life`, systemd at `/etc/systemd/system/life.service`.
