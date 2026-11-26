# Company expansion v3 — screening register (2026-11-26)

The active configuration remains the 112 previously selected companies, including 14 personal exceptions. 58 have adapters, 54 do not. These counts describe configuration, not successful live collection. No arbitrary target count.

## Revised gates

At least 1,000 global employees (verify consolidated employer rather than office headcount); product company, established enterprise or internal GCC; relevant data/AI team in Mumbai/MMR, Pune, Bengaluru, Gurugram/Noida or explicitly India-remote; no primarily IT services/consulting/staffing/outsourced analytics firm; no major ongoing crisis. Preserve the user's previous exclusions. Re-audit existing entries as well, particularly CRED, Upstox, Groww, Media.net and Netcore Cloud. Do not assume that an employer's global remote policy guarantees India eligibility.

Score: data/AI hiring 0–3; brand/financial stability 0–2; fit to at least one of analytics, product/growth, DS, AI/ML or DE 0–2; culture/policies 0–2; hiring 1–5 years 0–1. Cutoff 8/10. Record dated evidence for each component; unknown is unknown, not zero or a fabricated pass. Existing personal exceptions are grandfathered until explicit review. No new entry is approved merely by name recognition.

## Evidence-backed priority review

| Employer | Region | Workforce evidence | Local role evidence | Remaining checks |
|---|---|---|---|---|
| Equifax | Mumbai | ~15,000 at Dec 2025: https://assets.equifax.com/assets/corp/2025-Annual-Report.pdf | https://careers.equifax.com/en/jobs/j00180132/data-analyst/ (3–5 years) | culture, stability, portal adapter |
| Capital One | Bengaluru | ~76,300 at Dec 2025: https://ir-capitalone.gcs-web.com/static-files/0f92d64a-245b-4497-bc95-5433235d84cc | https://www.capitalonecareers.com/en/job/bengaluru/senior-associate-data-science/1732/102494439216 | culture, qualification, adapter |
| Booking Holdings | Bengaluru | https://www.sec.gov/Archives/edgar/data/1075531/000107553126000009/bkng-20251231.htm | https://www.bookingholdings.com/press-releases/booking-holdings-officially-opens-latest-center-of-excellence-in-bengaluru/ | hiring at level, culture, stability, adapter |
| TomTom | Pune | https://corporate.tomtom.com/investors/financial-publications/annual-reports | https://jobs.eu.lever.co/tomtom/?location=Pune%2C+India (DS II, 3–5 years) | current headcount, restructuring, EU Lever endpoint |
| NPCI | Mumbai | pending | https://careers.npci.org.in/jobs/Careers/190737000001300344/Agentic-AI-Data-Scientist?source=CareerSite | headcount, qualification, culture, adapter |

## Remaining screening queue (not approved)

Mumbai: HERE Technologies, M&G Global Services, IFF, Nielsen, Fiserv, Moody's, Bloomberg, Sony Music Entertainment, Sony Pictures Entertainment, PayU, Aon, Marsh McLennan (internal GCC only), Maersk.

Bengaluru: Wayfair, Sabre, ServiceNow, Microsoft, NVIDIA, Salesforce, SAP Labs, Amadeus, eBay, Fidelity Investments, Dell Technologies, Cisco.

Pune: NiCE, SAS, PTC, BMC Software, Siemens, Philips, Michelin, Western Union, Wolters Kluwer.

Gurugram/Noida: Cvent, Agoda, Fidelity International, American Airlines, Samsung, Stryker, Boston Scientific.

Remote India: Atlassian, Coinbase, Twilio, Akamai, Elastic, Confluent, GitLab, HubSpot, Shopify, Zoom, Oportun, Dropbox. Verify explicit India eligibility on individual roles and headcount/stability.

## Activation checklist

1. Record headcount, finance/restructuring, hiring, domain and culture evidence; compute rubric score.
2. Locate employer-authorized public career portal and verify source/adaptor with representative listings, dates, locations and links. Do not bypass blocks or rate limits.
3. Add to ats_config.json only after approval; set verified only after actual successful adapter test. A type:none entry will not collect jobs.
4. Review source status and gaps on every refresh. Extend existing Expedia coverage to Bengaluru and NielsenIQ to Gurugram after location verification.
5. Complete the existing 54 missing adapter integrations in batches. Existing adapters may also fail at runtime.

This register is a research backlog, not a claim that every company passes the rubric or is actively collecting.
