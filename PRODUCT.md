# PriceTruth product pilot

PriceTruth is sold audit-first, not as a new SaaS dashboard. Demand is not
yet proven; the pilot below is the validation test.

## Buyer and pain

First buyer: agencies and freelancers running multilingual client sites for
restaurants, tours, clinics, and small hotels. Their visible pain is a stale
price in one locale, schema that disagrees with the page, a missing item, or
a checker that reports clean while evidence is missing.

Second buyer: multilingual or multi-currency stores exposed to feed versus
landing-page price mismatch. Third: AI-agent teams that need a false-clean
rate for their checker, sold as a one-off checker audit before any platform.

## Pilot offer

**PriceTruth Audit: USD 79 one-off founding pilot, first 3 paid customers.**

- One site, up to 3 locales, up to 100 price points, with regional and
  variant source tuples counted inside that cap.
- Compare visible price, JSON-LD/schema, and feed or CSV source of truth.
- Check currency, formatting, rounding, tax label, missing and extra items.
- Plant 20 known faults in a customer-approved test copy and measure how
  many the existing checker catches and how many pass silently.
- Report within 72 hours with page URL, screenshot, time, expected and shown
  canonical minor units, coverage denominator, and unresolved evidence.
- Clean is only claimed at complete coverage. Missing or ambiguous evidence
  is `unresolved`, never clean.

Price ladder after proof: USD 149 for the next 10 audits, then USD 249
standard audit up to 5 locales and 200 price points. Optional monitoring
after a paid audit: USD 29/month founding for one site, then USD 49/month.
These are price hypotheses to test, not proven willingness to pay.

## Validation test before more build

14 days, 40 qualified accounts: 25 multilingual-site agencies/freelancers and
15 multi-currency stores. Qualification: live site, at least two locales,
visible prices. Outreach includes one real public finding, not a full free
audit, and the USD 79 founding offer. The goal is the first paid customer
and proof, not maximum first-deal price.

Predeclared thresholds: at least 8 replies, 5 calls, 3 paid pilots, and 2 of
those accepting monitoring or a second-site audit. Internal quality gate:
20 planted faults, recall at least 90%, every false alarm manually reviewed.

Kill or pivot rule: fewer than 2 paid pilots after 40 qualified outreaches
and 5 calls means do not build SaaS. Test the separate Checker Audit at
USD 499 for agent teams: 50 planted cases, false-clean rate, and calibration
report. If buyers ask for fixing rather than monitoring, reprice as a
managed service.

## Packaging, integrations, trust

Packaging: one-off Audit, monthly Monitoring, Agency up to five sites.
Integrations in order: CSV/JSON/sitemap, email/Slack/webhook alerts, GitHub
Action and CLI, Sentry issue creation, Shopify/WooCommerce feeds.

Pilot trust rules: public pages only, no customer credentials, deterministic
checks before any model judgment, screenshots retained 30 days and deleted
on request, simple DPA. No SOC 2 claim. For agent teams later, run inside
customer CI or self-host because trace data is sensitive.

Onboarding: site URL, locales, regions, variants, and source of truth in one
form; source export must carry source id, URI or file name, version,
retrieved-at time, and content hash when available. A 15-minute call fixes
currency, rounding, tax, jurisdiction, price-role, quantity, validity, and
source-precedence rules before extraction. First report within 72 hours.

First-customer package: founding audit USD 79, one site, 3 locales, 100
price points including region/variant tuples, visible/schema/feed comparison,
20 planted faults plus healthy regional/variant decoys, JSON and
Markdown evidence, 15-minute findings call. No dashboard, no credentials, no
SaaS promise. Monitoring is offered only after the paid audit proves value.

## Product core shipped in this round

`src/audit.py` is the sellable deterministic core: canonical money in minor
units with ISO currency and scale, localized digit/separator parsing that
refuses ambiguous forms, regional/variant source tuples with provenance and
freshness gates, visible/schema/feed/source comparison, explicit separable
and conservative denominators, multi-axis evidence state, unresolved instead
of false-clean, evidence hash, trace attributes, JSON and Markdown reports,
CSV/JSON CLI.

Example:

```bash
.venv/bin/python src/audit.py examples/pilot-audit.json \
  --json-out /tmp/pricetruth-audit.json --md-out /tmp/pricetruth-audit.md
```

## Trust sheet for first customer

- Collected: structured price tuples, source provenance, hashes, verdicts, timestamps. Not collected by default: prompts, responses, customer credentials, personal data.
- Content capture off unless the customer opts in per environment. Scrubbing happens before send.
- Evidence pack exported to customer-controlled storage; Sentry traces are operational evidence with 30-day full-fidelity retention, not the archive.
- No certification claims PriceTruth does not hold. Data custody is minimised instead of imitating enterprise compliance.
- Monitoring meter, if the pilot converts: audited claims or monitored regional tuples per month, reviewer seats included, one primary meter only.
