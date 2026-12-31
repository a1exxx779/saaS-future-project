# ZELQORA on Render's free plan

A way to put ZELQORA online for a demo or a trial at no cost. It uses two things from Render: one free web service, which runs the website, the API and the background work together, and one free PostgreSQL database. `render.yaml` in this repository describes both.

**Use it with test data only, never for customers.** On the free plan:

- **The database is deleted 30 days after it is created**, with 14 more days to upgrade it. There are no backups.
- The service sleeps after 15 minutes without a request, and takes a minute or more to wake up. A connected agent reports every 30 seconds, so it keeps the service awake. While the service sleeps, nothing is watched.
- The 750 free hours a month cover one service that is always on. A second one in the same workspace would use them up.
- Email can't be sent through the usual ports (25, 465 and 587). See [Email](#email).

Render's own description of these limits: <https://render.com/docs/free>.

## Set it up

1. In the Render dashboard choose **New**, then **Blueprint**, and connect this repository. Render finds `render.yaml` and shows one web service and one database, both on the free plan. If it shows a price, stop there.
2. Fill in `FIRST_ADMIN_EMAIL`, the address you will sign in with, and apply. Render makes the passwords and keys itself. The first build takes several minutes.
3. When the service is live, open its **Environment** page in Render and copy `FIRST_ADMIN_PASSWORD`.
4. Open the service's address (`https://….onrender.com`) and sign in with that email and password. Then change the password in ZELQORA, under **Settings**. The one shown in Render stops working, and restarts don't bring it back.
5. Open **Audit Log** and look at the IP column of your sign-in. It should be your own public address, the one a "what is my IP" page shows. If it isn't, see [Visitors' addresses](#visitors-addresses) before you give anybody else access.

The region is Frankfurt, and Render can't change it later. A new version is deployed after every change to `main` whose checks have passed, also when only documentation changed. Each one uses some of the build minutes Render includes per month (500 on the Hobby plan, <https://render.com/docs/build-pipeline>). To leave one out, put `[skip render]` in the commit message.

To connect a cluster, use **Connect Cluster** in ZELQORA. The commands it shows already contain the service's address.

### If something goes wrong

- **The sync keeps saying it is creating the database.** Open **Resources** in the Blueprint. If `zelqora-db` is *Available* there, the database is ready and only the sync is stuck: choose **Manual sync**, which should create just the web service. Then check `FIRST_ADMIN_EMAIL`, as below.
- **ZELQORA answers "Invalid email or password" the first time.** Look at the service's **Environment** page. A manual sync can leave `FIRST_ADMIN_EMAIL` out, and then no account is created; the service's log has a line starting `WARNING: there is no account yet`. Add `FIRST_ADMIN_EMAIL` with your address, deploy, and sign in with the same `FIRST_ADMIN_PASSWORD`.

- **A deployment fails after about 15 minutes, and the version before stays up.** Look at the deployment's log in Render. If it stops after `Running upgrade`, the new version waited for a table that another connection used. Up to version 2.8.0 every open page of ZELQORA held such a connection. Newer versions end those when they start, and say so in the log. Choose **Manual Deploy** to try again.

## Keep these safe

- `ZELQORA_ENC_KEY` decrypts what the database holds encrypted, such as alert addresses and AI keys. If it is lost, those have to be entered again. To replace it, see below.
- `ACTION_SIGNING_PRIVATE_KEY` signs the fixes sent to agents. If it changes, every agent needs the new public key before it accepts another fix.

Render keeps both when it deploys again. Deleting the service deletes them.

### Replace the encryption key

1. On the service's **Environment** page, copy the value of `ZELQORA_ENC_KEY`. Add `ZELQORA_ENC_KEY_PREVIOUS` with that value.
2. Give `ZELQORA_ENC_KEY` a new value: at least 32 random characters, for example from a password manager. Keep a copy of both keys there until the end. Save both changes together with **Save and deploy**.
3. Open **Settings**, **This server** after about ten minutes. **Encryption key** says whether the previous key can go (you see it if your address is in `OPERATOR_EMAILS`).
4. When it can, delete `ZELQORA_ENC_KEY_PREVIOUS` on the **Environment** page, and choose **Save and deploy** again.

More about it is in the README, under [Replacing the encryption key](../README.md#replacing-the-encryption-key).

## Email

Without a mail server the first admin is the only account: nobody else can sign up, not even with an invite, and a forgotten password can't be reset. A trial with several people needs one.

Choose a mail provider that accepts port 2525, and add these on the service's **Environment** page, then deploy: `SMTP_HOST`, `SMTP_PORT` (`2525`), `SMTP_USERNAME` and `SMTP_PASSWORD` (the login and key the provider gives you for SMTP, not your own sign-in), and `SMTP_FROM` (a sender address you verified there).

## Who can join

Only people you invite: `render.yaml` sets `SIGNUP_INVITE_ONLY` to `true`, because anybody can find the address. Set up [email](#email) first, then create an invite under **Settings**, **People** with the person's address. They open the link they get and choose a password. Your organization is on the Free plan, which has room for 3 users.

That adds the person to **your** organization, where they see your clusters. For a new customer, who should get an organization of their own:

1. Add `OPERATOR_EMAILS` on the service's **Environment** page, with the address you sign in with, and save. Render deploys again.
2. Open **Settings**, **This server**, which is now there. Under **New customers**, enter the person's address and a name for their organization.
3. They open the link they get and choose a password. They are the admin of a new, empty organization on the Free plan. Neither of you sees the other's clusters or members.

Somebody who already has an account in your organization has to be removed from it first: an account belongs to one organization.

To let anybody sign up, each with an organization of their own, set it to `"false"` in `render.yaml`.

## Visitors' addresses

Limits on sign-in attempts and the audit log use the visitor's address, which Render's proxies pass on. Render doesn't document those proxies' addresses, so `TRUSTED_PROXY_IPS` in `render.yaml` lists private addresses, and Cloudflare's, which is in front of Render.

If the audit log shows another address than yours, a proxy is missing from that list. Nobody gets in because of it, but visitors then share one address and one set of limits, so one person's wrong passwords can slow down everybody. Add the address the audit log shows to the list.

## After 30 days

- **To start again with an empty database:** delete `zelqora-db` in Render, then sync the Blueprint. It makes a new database, and the first admin again from the two `FIRST_ADMIN` settings, if both are still on the **Environment** page. Clusters have to be connected again.
- **To keep the data:** upgrade the database to a paid plan in Render before the 14 extra days end, and set the same plan in `render.yaml`.

## Before customers use it

At least a paid web service, which doesn't sleep, and a paid database, which has backups. Set their plans in `render.yaml`. The rest of the production setup, such as the choice of host, is item 9 of the roadmap (issue #163).

## Another address

To use your own domain, add it to the service in Render, and set `SAML_SP_BASE_URL` to it (for example `https://app.example.com`). Links in emails and alerts, and single sign-on, then use it.
