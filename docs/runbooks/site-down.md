# Runbook: site is down

heyfamlyapp.com is unreachable, erroring, or an alert (Sentry, UptimeRobot, nightly) says so.
Work top to bottom — each step narrows down which layer is broken.

## 0. Confirm it's actually down

```bash
curl -I https://heyfamlyapp.com/healthz/
```

Expect `HTTP/2 200` and `{"status":"ok"}`. Any other response (503, curl error, TLS failure) means
something is broken. Also check the certificate expiry:

```bash
echo | openssl s_client -connect heyfamlyapp.com:443 -servername heyfamlyapp.com 2>/dev/null \
  | openssl x509 -noout -dates
```

If the cert expired or is within 14 days, go to step 1a first.

## 1. SSH in and check the three things that keep the site up

```bash
ssh ec2-user@<LIGHTSAIL_IP>   # same host as LIGHTSAIL_IP in GitHub secrets
```

**a. The TLS certificate**

```bash
sudo certbot certificates
systemctl status certbot-renew.timer
```

If the cert expired, `certbot-renew.timer` (set up in `docs/deploy/tls-certbot.md`) didn't fire
or failed. Renew by hand:

```bash
sudo certbot renew
sudo systemctl reload nginx
```

**b. The containers (Postgres, Umami)**

```bash
cd /srv/family-app
docker compose -f deploy/docker-compose.yml ps
docker compose -f deploy/docker-compose.yml logs --tail=100 postgres
```

If `postgres` is down or unhealthy, the app can't reach its database — this is usually the
actual cause of a 500 on every page. Restart it:

```bash
docker compose -f deploy/docker-compose.yml up -d postgres
```

**c. gunicorn and nginx**

```bash
sudo systemctl status family-app   # gunicorn, deploy/gunicorn.service
sudo systemctl status nginx
sudo tail -100 /var/log/family-app/gunicorn-error.log
sudo tail -100 /var/log/nginx/error.log
```

Restart whichever is down or wedged:

```bash
sudo systemctl restart family-app
sudo systemctl restart nginx
```

## 2. If a bad deploy caused it: redeploy

`deploy.yml` runs on every push to `main`: tests, SSH to the box, `git reset --hard origin/main`,
migrate, collectstatic, restart. See `docs/deploy/migrations.md` for how it handles a migration
that can't get its lock — if the deploy log shows migrations failed after 3 attempts, the app is
**not** restarted and keeps serving the previous code; fix the lock holder and re-run the deploy
from the Actions tab rather than restarting services by hand.

To redeploy without a new commit: re-run the latest `Deploy to Production` run from the Actions
tab, or push an empty commit to `main`.

To roll back to a known-good commit instead of forward-fixing:

```bash
cd /srv/family-app
git fetch origin main
git reset --hard <last-good-sha>
sudo systemctl restart family-app
```

Only roll back the app, never run a migration backwards — see `docs/deploy/migrations.md` for why
migrations are expand/contract instead.

## 3. Still down after all of the above

Check DNS (`dig heyfamlyapp.com`) and the Lightsail instance itself in the AWS console — the
Terraform in `infra/` provisions the instance, but a change there needs `terraform apply`, not a
step in this runbook.

Once resolved, open or update the `source:nightly`/`bug` issue if a scheduled run caught it, and
record the root cause in it.
