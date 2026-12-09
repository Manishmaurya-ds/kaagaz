# Put Kaagaz online (step by step)

This guide puts Kaagaz on a free Oracle Cloud server so anyone can use it in their browser.
It takes about 45 minutes the first time. Any other Ubuntu server (a VPS with at least 2 GB RAM) works
the same way: skip to step 4.

**You need:** your Kaagaz repository on GitHub, a laptop (or an Android phone with the Termux app), and
optionally a domain name like `kaagaz.in`.

---

## 1. Create an Oracle Cloud account

1. Go to [oracle.com/cloud/free](https://www.oracle.com/cloud/free/) and sign up for the Free Tier.
2. Choose your **home region** carefully: **India West (Mumbai)** or **India South (Hyderabad)**.
   Free servers can only be created in the home region, and you can't change it later.

## 2. Create the server

1. In the Oracle console open **Compute → Instances → Create instance**.
2. **Image:** Canonical Ubuntu 24.04 (or 22.04).
3. **Shape:** click *Change shape* → **Ampere** → `VM.Standard.A1.Flex` → **2 OCPUs, 12 GB memory**.
   (This is inside the Always Free allowance.)
4. **Networking:** keep the defaults and make sure *Assign a public IPv4 address* is on.
5. **SSH keys:** choose *Generate a key pair for me* and click **Save private key**. Keep this file safe:
   it's the only way into your server.
6. Click **Create**. When it says *Running*, copy the **Public IP address**.

> If you see "Out of capacity", the free ARM servers in your region are all taken right now. Try again
> later, try another *availability domain*, or start with 1 OCPU / 6 GB.

## 3. Open the website ports in Oracle's network

Oracle blocks web traffic until you allow it.

1. On your instance page click the **Subnet** link, then the **Default Security List**.
2. Click **Add Ingress Rules** and add one rule:
   - Source CIDR: `0.0.0.0/0`
   - IP Protocol: TCP
   - Destination Port Range: `80,443`
3. Save.

## 4. Connect to your server

**Windows (PowerShell) or Mac/Linux (Terminal):**

```bash
ssh -i path/to/your-private-key.key ubuntu@YOUR_PUBLIC_IP
```

On Mac/Linux, if it complains about permissions, run `chmod 600 path/to/your-private-key.key` first.
**Android:** install Termux, run `pkg install openssh`, copy the key into Termux and use the same command.

## 5. Install Kaagaz with one command

Replace `USER` with your GitHub username.

```bash
curl -fsSL https://raw.githubusercontent.com/Manishmaurya-ds/kaagaz/main/deploy/setup.sh | sudo bash -s -- \
  --repo https://github.com/Manishmaurya-ds/kaagaz.git
```

It installs Docker, adds swap memory, opens the server's own firewall, downloads Kaagaz and starts it.
The first build takes 10 to 20 minutes. When it finishes it prints your address: **http://YOUR_PUBLIC_IP**.
Open it on your phone. 🎉

Kaagaz starts again by itself after a crash or a reboot.

## 6. Use your own domain with HTTPS (recommended)

1. Buy a domain (for example from any Indian domain seller).
2. In the domain's DNS settings add an **A record**: name `@`, value `YOUR_PUBLIC_IP`.
   Wait until it works (`ping your-domain.in` shows your IP; usually minutes, sometimes a few hours).
3. Run the setup again with your domain:

```bash
sudo bash /opt/kaagaz/deploy/setup.sh --repo https://github.com/Manishmaurya-ds/kaagaz.git --domain your-domain.in
```

Caddy (included) gets a free HTTPS certificate automatically. Your site is now **https://your-domain.in**.

## 7. Get an alert if the site goes down

Create a free account at an uptime monitoring service such as UptimeRobot and add an HTTP monitor for:

```
https://your-domain.in/healthz
```

It answers `ok` when Kaagaz is healthy. You'll get an email or app notification if it stops answering.

## 8. Stop Oracle from switching off your "idle" server

Oracle may stop Always Free servers that look idle for a week. A busy site is fine, but to be safe you can
upgrade your Oracle account to **Pay As You Go**. You still pay nothing while you stay inside the free
limits. Set a small **budget alert** in the Oracle console so you'd be warned before any charge.

---

## Everyday commands

Run these on the server (after `ssh`):

| What | Command |
|---|---|
| Update to the newest version from GitHub | `sudo bash /opt/kaagaz/deploy/update.sh` |
| Change settings (UPI, limits, domain…) | `sudo nano /opt/kaagaz/.env` then the update command |
| See what's happening (logs) | `cd /opt/kaagaz && sudo docker compose logs -f --tail 100` |
| Is it running? | `cd /opt/kaagaz && sudo docker compose ps` |
| Restart | `cd /opt/kaagaz && sudo docker compose restart` |

## Settings you'll probably change (`/opt/kaagaz/.env`)

| Setting | Example | What it does |
|---|---|---|
| `RATE_LIMIT_PER_HOUR` | `150` | Tasks each visitor can run per hour (0 = no limit) |
| `MAX_JOBS` | `2` | Tasks the server runs at the same time (2 suits 2 OCPUs) |
| `LIMIT_NOTE` | *(text)* | Your own explanation shown when someone hits a limit |

## Later: turn on donations (optional)

Donations are off, and nothing about payments shows on the site. When you want them, add these to
`/opt/kaagaz/.env` and run the update command:

| Setting | Example | What it does |
|---|---|---|
| `DONATE_UPI` | `yourname@okaxis` | Shows a Support page with a UPI QR code |
| `DONATE_NAME` | `Manish Kumar Maurya` | Name shown in people's UPI app when they pay |
| `DONATE_LINKS` | `GitHub Sponsors\|https://github.com/sponsors/USER` | Extra donate buttons, comma-separated |

## Troubleshooting

- **The site doesn't open:** check step 3 (security list) and that `sudo docker compose ps` shows *running*.
- **HTTPS doesn't work:** the domain's A record must point to your server before the first visit.
  Check with `sudo docker compose logs caddy`.
- **Big files fail:** increase `MAX_UPLOAD_MB`, or lower `MAX_JOBS` so each task gets more memory.
