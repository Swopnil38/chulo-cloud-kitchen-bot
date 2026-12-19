# Security Policy

Chulo handles customer names, phone numbers and addresses, payment confirmations and Meta access
tokens, so we take security reports seriously. Thank you for helping keep kitchens and their customers
safe.

## Supported versions

Security fixes are released for the latest minor version only. Please upgrade before reporting.

| Version | Supported |
|---|---|
| 0.2.x | Yes |
| < 0.2 | No |

## Reporting a vulnerability

**Please do not open a public issue, pull request or discussion for a security problem.**

Report it privately with GitHub's private vulnerability reporting:
[**Report a vulnerability**](https://github.com/Swopnil38/chulo-cloud-kitchen-bot/security/advisories/new)
(repository **Security** tab -> **Report a vulnerability**). If that is not available, contact the
maintainer via GitHub [@Swopnil38](https://github.com/Swopnil38) and ask for a private channel, without
sharing the details publicly.

Please include:

* the affected version or commit, and the configuration that matters (channel, payment method,
  `APP_ENV`, printer backend);
* steps to reproduce or a proof of concept, using fake data only;
* the impact you expect (for example "an order can be marked paid without payment").

What to expect:

* an acknowledgement within **7 days**;
* an assessment and a plan, or questions, within **14 days**;
* a fix released as a patch version with a GitHub security advisory, crediting you unless you prefer
  otherwise. Please give us a reasonable time to release the fix before disclosing publicly.

## Scope

In scope, especially:

* **Webhook signatures**: anything that lets a request to `/webhooks/*` be processed without a valid
  Meta `X-Hub-Signature-256`, or lets one customer act on another customer's session or order.
* **Payment verification**: marking an order paid without a verified eSewa / Khalti transaction for the
  right amount, replaying or forging payment callbacks, guessing pay links (`/pay/*` tokens), or
  bypassing staff confirmation for Fonepay.
* **Secrets and personal data**: leaks of `.env` values (Meta tokens, app secret, merchant keys,
  `APP_SECRET_KEY`, `KITCHEN_PASSWORD`) or of customer phone numbers and addresses through logs, error
  pages, tickets, Excel exports or HTTP responses.
* **Kitchen board**: authentication or CSRF bypass on `/kitchen`, or reaching it through the tunnel
  (only `/webhooks`, `/pay` and `/healthz` should be exposed).
* Injection: SQL, template or spreadsheet formula injection from customer-supplied text.

Out of scope:

* Vulnerabilities in Meta, eSewa, Khalti, Fonepay, Cloudflare or Ollama themselves (report those to the
  vendor).
* Problems that need an already compromised kitchen computer or someone with the `.env` file.
* Running with `APP_ENV=dev`, test-mode merchant keys, or a configuration the docs mark as unsafe for
  production.
* Denial of service by flooding, and missing security headers without a demonstrated impact.

## Keeping your installation safe

* Run with `APP_ENV=prod`: Chulo then refuses to start without the secrets it needs.
* Never commit `.env`, and rotate Meta tokens and merchant keys if they may have leaked.
* Expose the app only through the provided Cloudflare Tunnel config, keep the kitchen board on the LAN,
  and use a strong `KITCHEN_PASSWORD`.
* Run `make doctor` after every change and keep Chulo updated. See
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#13-security-notes) and
  [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for details.
