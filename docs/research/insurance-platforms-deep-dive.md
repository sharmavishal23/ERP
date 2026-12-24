# How insurance platforms work, and what an insurance ERP needs

Research date: 24 December 2026. Focus: general, health and motor insurance, with India as the reference market.

**How to read this.** Statements with a link come from that source. Statements without one are standard industry practice or my own design judgement, not something I verified. Most Indian regulatory points come from law firms and press rather than the original circulars. Check the original text before building a compliance rule on any of them; section 11 lists the ones that matter most.

**Terms with two meanings, both covered here**

| Term | Meaning A | Meaning B |
|---|---|---|
| POS | Point of sale: the counter, app or partner checkout where a policy is sold | POSP: *Point of Sales Person*, a licensed category of seller in India |
| Purchase | The customer buying a policy (section 4) | The company buying repairs, surveys and services (section 6) |
| DOA | Delegation of Authority: who may approve what, up to which amount (section 7) | |

---

## 1. Summary

1. **An insurance platform is not a normal ERP with a policy screen.** Its centre is the *policy*, a contract that changes over time, and the *claim*, a cost that is uncertain for months or years. A standard ERP handles neither. It handles the ledger, vendors, payroll and tax around them.
2. **The usual shape is five layers:** channels (POS, portals, partner APIs), CRM, insurance core (product, policy, billing, claims, reinsurance), ERP/finance, and data/compliance. A subledger translates insurance events into accounting entries.
3. **What you need depends on which licence the business holds.** A broker does not need reserving, reinsurance or actuarial accounting. An insurer cannot operate without them. This is the first decision to make.
4. **Claims is the largest cost and the hardest workflow.** Indian non-life insurers' net incurred claims were 82.88% of net earned premium in 2024-25 ([IRDAI Annual Report](https://lifeinscouncil.org/component/IRDAI%20Annual%20Report%202024-25.pdf), I.2.2.26).
5. **Deadlines are product requirements in India.** Examples are one hour for cashless pre-authorisation and 24 hours to appoint a surveyor. The system needs timers and escalations from day one.
6. **The market is changing right now.** Bima Sugam, the industry marketplace, opened with motor products this month, and commission caps have been proposed. Build commission and channel rules as configuration, not code.

**Recommendation:** unless you already have an insurer client, build first for **brokers and their POSP networks**. Section 9 gives the reasons, the risks and a phased scope.

---

## 2. Who is involved, and what each one needs

| Player | Role | Holds the risk? | Main system |
|---|---|---|---|
| Insurer | Designs products, underwrites, pays claims | Yes | Full core suite plus ERP |
| Reinsurer | Insures the insurer | Yes | Treaty and claims system |
| Broker | Represents the customer, places with many insurers | No | Broker management system plus CRM |
| Corporate agent (often a bank) | Sells for a limited set of insurers | No | CRM/POS inside its own system |
| Individual agent | Represents an insurer | No | Agent app |
| POSP | Sells simple products under an insurer or intermediary | No | Mobile POS app |
| MISP | Motor dealer selling insurance with vehicles | No | Dealer POS |
| MGA | Underwrites and administers on an insurer's behalf | Usually no | Light core suite plus delegated-authority reporting |
| TPA | Processes health claims for insurers | No | Health claims system |
| Surveyor / loss assessor | Assesses the loss | No | Survey app |
| Garage / hospital | Provides the repair or treatment | No | Provider portal, claims exchange |

**What sells in India (2024-25, share of premium)**

| Channel | General insurers | Health: group | Health: individual |
|---|---|---|---|
| Brokers | 40.08% | 52.99% | 10.77% |
| Individual agents | 19.96% | 3.70% | 72.19% |
| Direct | 23.65% | 26.16% | 9.22% |
| Corporate agents | 8.69% | 17.08% | 6.89% |

Source: [IRDAI Annual Report 2024-25](https://lifeinscouncil.org/component/IRDAI%20Annual%20Report%202024-25.pdf), tables II.11 and II.12. Health direct and corporate agent figures are sums of the report's sub-rows. The remaining channels are small or grouped as "others".

There were 27.18 lakh POSPs at 31 March 2025, of whom 14.81 lakh were sponsored by 302 brokers (same report, table II.7).

### Which modules each business needs

●  essential   ○  useful   –  not needed

| Module | Insurer | MGA | Broker | Corporate agent | TPA |
|---|---|---|---|---|---|
| CRM: leads, service, renewals | ● | ● | ● | ● | ○ |
| POS / quote and issue | ● | ● | ● | ● | – |
| Product and rating engine | ● | ● | ○ (compare insurer quotes) | – | – |
| Underwriting | ● | ● | ○ (prepare submissions) | – | – |
| Policy administration | ● | ● | ○ (policy register) | ○ | ○ (member data) |
| Premium billing and collection | ● | ● | ○ | ○ | – |
| Claims: decide and pay | ● | ○ | – | – | ● (process) |
| Claims: assist and track | – | ○ | ● | ○ | – |
| Reserves | ● | ○ | – | – | ○ |
| Reinsurance | ● | ○ | ● if a reinsurance or composite broker | – | – |
| Commission: pay out | ● | ● | ● (to POSPs) | ○ | – |
| Commission: reconcile income | – | ● | ● | ● | – |
| Provider network and procurement | ● | ○ | – | – | ● |
| Finance, HR, tax | ● | ● | ● | ● | ● |
| Actuarial / Ind AS 117 | ● | – | – | – | – |

---

## 3. Platform architecture

```mermaid
flowchart TB
  subgraph CH[1. Channels]
    A[Branch / POS] --- B[Agent and POSP app] --- C[Customer portal] --- D[Partner and dealer API] --- E[Marketplaces]
  end
  subgraph CRM[2. CRM]
    F[Leads and quotes] --- G[Customer 360] --- H[Service and complaints] --- I[Renewals]
  end
  subgraph CORE[3. Insurance core]
    J[Product and rating] --> K[Underwriting] --> L[Policy admin]
    L --> M[Billing] 
    L --> N[Claims]
    L --> O[Reinsurance]
    N --> O
    M --> P[Commission]
  end
  subgraph ERP[4. ERP and finance]
    Q[Insurance subledger] --> R[General ledger]
    S[Vendors and purchase] --> R
    T[HR, payroll, tax, treasury] --> R
  end
  subgraph X[5. Shared services]
    U[Workflow and DOA] --- V[Documents] --- W[KYC and fraud] --- Y[Audit and reporting]
  end
  CH --> CRM --> CORE
  M --> Q
  N --> Q
  O --> Q
  P --> Q
  N --> S
  X -.-> CORE
```

**The rule that keeps this clean: one owner per fact.**

| Data | Owner | Others |
|---|---|---|
| Lead, conversation, service ticket | CRM | – |
| Coverage, sum insured, endorsements | Policy admin | CRM shows a read-only copy |
| Money due and received | Billing | ERP gets postings |
| Loss, reserve, settlement | Claims | ERP gets postings, reinsurance gets cessions |
| Vendor master, bank details | ERP | Claims refers to it |
| Legal books | General ledger | Never edited from the core |

**Existing products**

- *Insurer core suites:* Guidewire sells policy, billing and claims as separate products. Gartner's September 2026 [Critical Capabilities report](https://www.gartner.com/en/documents/8381981) also covers Duck Creek, Majesco, Sapiens and Insuresoft. [Socotra](https://www.socotra.com/policy/) is a cloud, API-first core.
- *Broker systems:* [Applied Epic](https://www1.appliedsystems.com/en-us/resources/demos/applied-epic-for-salesforce) connects with Salesforce to sync accounts, policies and activities, and can turn upcoming renewals into opportunities by rule.
- *CRM:* Salesforce's insurance product includes [matching carrier commission statements to policies and calculating producer splits](https://www.salesforce.com/en-us/wp-content/uploads/sites/4/Industry%20-%20Financial%20Services/A360-for-Insurance-Agencies-and-Brokerages.pdf).
- *ERP add-ons:* [Odoo community modules](https://apps.odoo.com/apps/modules/18.0/pways_insurance_management) exist, but the ones I saw look too thin for an insurer. I did not test any.
- *Standards:* [ACORD's digital standards](https://www.acord.org/standards-architecture/acord-data-standards/next-generation-digital-standards) provide JSON/YAML definitions for insurance data. Use them as a naming reference even if no Indian partner asks for them.

---

## 4. Policy purchase: lead to renewal

```mermaid
flowchart LR
  A[Lead] --> B[Need and risk details] --> C[Quote] --> D[Proposal and KYC]
  D --> E{Auto-accept rules}
  E -- pass --> G[Payment]
  E -- refer --> F[Underwriter] --> G
  E -- decline --> Z[Decline with reason]
  F -- decline --> Z
  G --> H[Issue policy] --> I[Endorse / cancel] --> J[Renew or lapse]
  H --> K[Commission, reinsurance and accounts]
```

| Step | What happens | System must |
|---|---|---|
| Lead | From branch, POSP, website, renewal list | De-duplicate, assign, record source and consent |
| Risk details | Vehicle, health history, property details | Use product-specific forms; pre-fill from external data |
| Quote | Price from rates, discounts, add-ons, tax | Store inputs, rate version and expiry, so any quote can be reproduced |
| Proposal | Customer declares facts and signs | Keep signed evidence; non-disclosure disputes depend on it |
| KYC | Identity and tax checks | Block issue if incomplete |
| Underwriting | Accept, load the price, exclude, refer or decline | Record the rule or person that decided, and why |
| Payment | Full premium, instalment, deposit account | Do not start cover before premium is received |
| Issue | Schedule, wording, certificate | Number the policy, lock the version, deliver documents |
| Endorsement | Change mid-term | Create a new version, with pro-rata charge or refund |
| Cancellation | Free look, customer request, non-payment | Calculate refund and reverse commission |
| Renewal | Re-price and invite | Start early (e.g. 60/30/15/7/1 days); track reasons for loss |

**Rules that shape the data model**

- **No premium, no cover.** Section 64VB of the Insurance Act bars an insurer from assuming risk before premium is received, guaranteed or deposited. An agent must pass on collected premium in full, without deducting commission, within 24 hours excluding holidays. Refunds go directly to the insured, never to the agent's account ([text](https://www.advocatekhoj.com/library/bareacts/insurance/64vb.php)). So receipt time and cover start time are separate, audited fields.
- **Versions, not edits.** Keep two dates on each change: when it takes effect and when it was recorded. Otherwise you cannot answer "what was covered on the accident date, as known then?"
- **Motor policies have a new structure.** From 15 December 2026, private car and two-wheeler policies reportedly have four separately priced sections: third-party liability, liability to occupants, personal accident, and own damage ([Auto Grid](https://www.autogrid.shop/news/irdai-four-layer-motor-insurance-december-2026), citing IRDAI/CIR/MOT/10/2026). This is a secondary source, but it shows why product structure must be configurable.
- **Tax varies by product.** Individual life and health policies have been GST-exempt since 22 September 2025; group policies are still taxed at 18% ([Department of Financial Services](https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies)). Exempt sales also cost the insurer its [input tax credit](https://www.business-standard.com/finance/news/gst-cut-customers-may-not-get-full-benefit-as-itc-removal-weigh-on-insurers-125090401541_1.html).

**Group health is a separate workflow.** The employer keeps a prepaid cash deposit (CD) balance with the insurer. Joiners and leavers arrive as periodic lists, and each addition is [charged to that balance](https://www.policybazaar.com/corporate-insurance/articles/cash-deposit-balance-in-group-health-insurance). If it runs low, [new additions may be delayed](https://www.acko.com/group-health-insurance/blogs/cd-balance-in-group-health-insurance/). You need bulk upload with row-level errors, a CD ledger, low-balance alerts and three-way matching between HR list, insurer member list and premium charged.

---

## 5. Claims

### 5.1 The general flow

```mermaid
flowchart LR
  A[First notice of loss] --> B{Policy in force and loss covered?}
  B -- no --> R[Reject with reason and review]
  B -- yes --> C[Set reserve] --> D[Triage]
  D -- simple --> F[Auto-assess]
  D -- complex --> E[Survey / investigation]
  D -- suspicious --> S[Fraud unit]
  S --> E
  E --> F2[Adjuster decision]
  F --> G{Within authority?}
  F2 --> G
  G -- no --> H[Higher approver] --> P[Pay]
  G -- yes --> P
  P --> Q[Recover: salvage, third party, reinsurer] --> X[Close]
  X -.-> O[Reopen]
```

ServiceNow's documented [personal-lines workflow](https://www.servicenow.com/docs/r/financial-services-operations/insurance-claims/personal-lines-claims-workflows.html) follows the same pattern: notice, validation, adjuster evaluation, special investigation, manager approval, closure.

### 5.2 The claim data model

Guidewire's [public documentation](https://docs.guidewire.com/cloud/cc/202411/cloudapibf/cloudAPI/topics/112-CCFin/01-reserves/c_overview-of-reserves-in-ClaimCenter.html) shows a proven structure worth copying:

- **Claim:** one event.
- **Exposure:** one coverage plus one claimant. A single car crash may have three: own damage, third-party injury, third-party property.
- **Reserve:** money set aside for an exposure, before the final cost is known.
- **Cost type:** *indemnity* (paid to make the claimant whole) or *expense* (surveyor, lawyer, investigation).
- **Cost category:** finer detail, such as body repair or vehicle inspection.
- **Payment and recovery:** posted against the same lines.

> Outstanding = reserves set − payments made.
> Incurred = paid + outstanding − recoveries.

Never overwrite a reserve. Each change is a new transaction with user, reason and approval. Without this history, finance cannot explain a movement in profit.

### 5.3 Motor claim

1. Customer reports by app, call centre or garage, with photos, location, licence and registration.
2. System checks the policy, driver, vehicle use and previous claims.
3. Surveyor is appointed and inspects the vehicle.
4. Garage submits an estimate of parts, labour and paint.
5. Surveyor approves line by line, applying depreciation, deductible and add-ons such as zero depreciation.
6. The approval releases the work. In a cashless claim the garage [bills the insurer directly](https://www.policybazaar.com/motor-insurance/car-insurance/articles/cashless-car-insurance), and the customer pays their share.
7. Extra damage found later needs a *supplementary* estimate and approval.
8. Re-inspection, final invoice, payment, salvage of replaced parts.

**Total loss:** generally declared when repair cost exceeds [75% of insured declared value](https://www.zurichkotak.com/knowledge-center/car-insurance/a-quick-guide-to-total-loss-car-insurance-claim), or the vehicle is stolen and not recovered. This branches into valuation, salvage sale, registration cancellation and loan-holder payment.

**Third-party injury:** a legal case that may run for years. It needs a court calendar, lawyer panel, award interest and repeated reserve reviews.

### 5.4 Health claim

| Cashless | Reimbursement |
|---|---|
| Hospital checks eligibility | Patient pays the hospital |
| Hospital sends pre-authorisation with diagnosis and estimate | Patient submits bills, discharge summary and reports |
| Insurer or TPA approves, queries or declines | Insurer or TPA checks documents and raises one consolidated query |
| Enhancement requests during the stay | – |
| Final bill approved at discharge | Approved amount calculated |
| Insurer pays hospital later, less deductions | Insurer pays patient |

Rules to configure: waiting periods, pre-existing conditions, room-rent limits, co-pay, sub-limits, non-payable items, package rates, and shared family sum insured with reinstatement.

**Scale (2024-25):** 3.26 crore health claims worth ₹94,248 crore were paid. By number, 69% went through TPAs and 58% were cashless-only. Of claim *amounts* handled, 71% was paid, 14% disallowed under policy terms, 8.6% repudiated and 6.3% outstanding ([IRDAI Annual Report](https://lifeinscouncil.org/component/IRDAI%20Annual%20Report%202024-25.pdf), tables I.28-I.29). The 87.5% paid *by number* hides those deductions, so the system should itemise and explain every deduction.

**NHCX,** the national health claims exchange, carries pre-authorisation and claims in the FHIR data format. It is [not mandatory for hospitals](https://nirmitee.io/blog/is-nhcx-mandatory-hospitals-hmis-2026/) according to one integration vendor; insurers and TPAs were "advised" to adopt it.

### 5.5 Other lines

| Line | What is different |
|---|---|
| Property / fire | Large single losses, interim payments, underinsurance adjustment, several reinsurers |
| Marine cargo | Declarations under an open policy, general average, recovery from carriers |
| Travel | Overseas assistance company, foreign currency, short policies |
| Crop / parametric | Paid on an index or area yield, in bulk, with no individual survey |
| Life | Death, maturity, surrender; nominee checks and early-claim investigation |

### 5.6 Deadlines to build as timers

| Event | Limit |
|---|---|
| Proposal decision | 7 days |
| Policy change | 7 days from request |
| Surveyor appointment (retail general) | 24 hours from claim report |
| Survey report | 15 days from appointment |
| General claim decision | 7 days from survey report |
| Cashless pre-authorisation | 1 hour |
| Discharge authorisation | 3 hours |
| Non-cashless health claim | 15 days from submission |
| Death claim | 15 days; 45 if investigated |
| Free-look period / refund | 30 days / 7 days |
| Complaint resolution | 14 days |

Source: [Tuli & Co summary](https://www.legal500.com/intelligence/india/insurance/irdai%27s-update-on-turnaround-times-for-insurance-companies) of IRDAI's 2024 rules (October 2024). If discharge authorisation exceeds three hours, the insurer [bears any extra hospital charge](https://www.businesstoday.in/personal-finance/insurance/story/health-insurance-irdai-sets-3-hour-time-limit-for-insurers-to-clear-cashless-claims-details-here-431354-2024-05-29). General insurers also [cannot reject a claim for want of documents](https://business-standard.com/finance/insurance/general-insurer-cannot-reject-claims-citing-lack-of-documents-irdai-124061100946_1.html).

Each timer needs a start event, pause rules (if permitted), a warning level, an escalation owner and a breach log.

### 5.7 Controls against leakage

*Leakage* is the gap between what should have been paid and what was. One vendor brief puts it at [5-10% of claims paid](https://www.hyland.com/-/media/Project/Hyland/HylandV2DotCom/pdfs/nuxeo_insurance_brief_claims-leakage.pdf?sc_lang=en); treat that as indicative.

- Duplicate checks on vehicle, invoice, hospital bill, bank account and phone number.
- Rate cards for parts, labour and medical packages.
- Fraud flags: claim soon after inception, repeated garage-surveyor pairs, reused photos.
- Mandatory salvage and third-party recovery questions before closure.
- Sample audit of closed files, including auto-approved ones.

---

## 6. Purchases and vendors

Insurance has two purchasing streams. Keep them apart.

| | Claims purchasing | Corporate purchasing |
|---|---|---|
| Buys | Repairs, parts, surveys, medical care, legal, towing | IT, rent, marketing, stationery |
| Trigger | A claim | A department request |
| Control | Policy coverage, rate card, reserve | Budget |
| Accounting | Claim cost, by exposure | Operating expense |
| Lives in | Claims, with vendor master from ERP | ERP |

**Claims purchasing flow:** empanel vendor → agree rates → assign job from claim → estimate → approve (acts as the purchase order) → complete → invoice → match → pay → score vendor.

**Four-way match for repairs:** approved estimate, supplementary approvals, completion proof, invoice. Pay only the matched amount.

**Corporate purchasing flow:** request → budget check → quotations → purchase order → receipt → invoice match → payment.

**Vendor record needs:** licence and expiry, GSTIN and PAN, verified bank account, service area, agreed rates, turnaround, quality score, conflict-of-interest flag and blacklist status. Bank-detail changes need a second approver, because this is a common fraud route.

ERP features that insurers use little: manufacturing, warehousing and heavy inventory. The exception is **salvage**, which behaves like stock: receive, value, auction, sell, collect.

---

## 7. Delegation of Authority (DOA)

Every insurer runs on authority limits. In ClaimCenter, a transaction above the user's authority [must be approved by another user](https://docs.guidewire.com/cloud/cc/202411/cloudapibf/cloudAPI/topics/112-CCFin/01-reserves/c_overview-of-reserves-in-ClaimCenter.html). Oracle's Siebel checks limits [per coverage and for the whole claim](https://docs.oracle.com/cd/F26413_61/books/InsuranceSIA/c-Opening-Reserves-ahc1034599.html).

**Illustrative matrix (invented numbers; each company sets its own)**

| Action | Executive | Manager | Regional head | Head office | Committee |
|---|---|---|---|---|---|
| Accept risk (sum insured) | ₹25 lakh | ₹1 cr | ₹5 cr | ₹25 cr | Above |
| Premium discount | 5% | 10% | 15% | 25% | Above |
| Claim reserve | ₹1 lakh | ₹5 lakh | ₹25 lakh | ₹1 cr | Above |
| Claim settlement | ₹50,000 | ₹3 lakh | ₹15 lakh | ₹75 lakh | Above |
| Claim rejection | Recommend | Recommend | Approve | Approve | Large cases |
| Ex-gratia payment | – | – | Recommend | ₹5 lakh | Above |
| Vendor bank change | Request | Approve | – | – | – |
| Purchase order | ₹25,000 | ₹2 lakh | ₹10 lakh | ₹1 cr | Above |

**Engine requirements**

- Limits by role *and* product, branch, amount, currency and date range.
- Test the **cumulative** claim amount, not each payment. Otherwise staff can split payments to stay under a limit.
- The person who creates a transaction cannot approve it. The surveyor cannot approve payment.
- Leave delegation with start and end dates, never above the delegator's own limit.
- Changing the matrix itself needs approval and keeps history.
- Record which matrix version applied to each decision.

A broker needs DOA too: discounts, POSP payouts, refunds, expenses and vendor payments.

---

## 8. CRM, POS and ERP in detail

### 8.1 CRM

| Area | Requirements |
|---|---|
| Party model | Person or company can be proposer, insured, nominee, claimant, driver, agent or vendor at once |
| Household / corporate group | Family links; parent and subsidiary companies |
| Sales | Lead scoring, pipeline, quote comparison, broker submissions (RFQ) |
| Renewals | Expiry diary, task lists, reminders, lapse reasons |
| Service | Endorsement, claim status and document requests in one inbox |
| Complaints | Separate from service; statutory timers, root cause, regulator export |
| Consent | Purpose, channel, timestamp, withdrawal, do-not-call |
| Partner CRM | Recruit, train, certify, activate and rate agents and POSPs |

Main metrics: quote-to-policy conversion, renewal retention, policies per customer, time to issue, complaint rate.

### 8.2 POS

**Counter / partner POS:** quick quote, KYC capture, payment by UPI/card/cash, instant certificate, reprint, cancellation, shift closing and cash deposit.

**What makes it different from retail POS**

- There is no stock. The "item" is priced on the spot from risk details.
- A sale can be *pending*: paid but awaiting inspection or underwriting.
- Void is not simple. After issue it is a cancellation, with refund rules.
- Money collected may belong to the insurer, so it must not mix with own income.
- If offline sales are allowed, cover must not be confirmed until the policy is actually issued.

**Partner API:** quote → proposal → payment confirmation → issue → document → cancel, plus status callbacks. Every write call needs an idempotency key, so a retry cannot issue two policies. Reconcile daily: partner sales vs payments vs policies issued.

**POSP operations.** Eligibility is generally age 18+, class 10 pass and [15 hours of training plus an exam](https://corporate.cyrilamarchandblogs.com/2022/09/point-of-sales-persons-an-alternate-distribution-channel-for-insurers/). A POSP may be tied to only one insurer or intermediary at a time, and that sponsor carries responsibility (same source, 2022). The system must therefore:

- onboard with PAN, Aadhaar, bank and education checks, plus a duplicate check;
- deliver training, log hours, run the exam and issue the certificate;
- block sale of products a POSP is not allowed to sell;
- tag every policy to its seller, and pay commission by slab with clawback on cancellation.

### 8.3 ERP and finance

| Standard ERP | Insurance-specific additions |
|---|---|
| General ledger, payables, receivables | Insurance subledger, premium and commission accounting |
| Bank reconciliation | High-volume matching of receipts to proposals; suspense account |
| Fixed assets, budgets | Expense-of-management tracking by line of business |
| HR and payroll | Agent and POSP payouts, licence expiry |
| Tax | GST by product, tax deducted on commission, reverse charge |
| Treasury | Investment and solvency reporting (insurer) |

**Example: insurer sells a 12-month policy** for ₹12,000 + 18% GST, commission 10%. This is simplified traditional accounting.

| Event | Debit | Credit |
|---|---|---|
| Premium received before issue | Bank 14,160 | Proposal deposit 14,160 |
| Policy issued | Proposal deposit 14,160 | Written premium 12,000; GST payable 2,160 |
| Commission due | Commission expense 1,200 | Payable to agent 1,200 |
| At issue, all unearned | Change in unearned premium 12,000 | Unearned premium reserve 12,000 |
| Each month | Unearned premium reserve 1,000 | Change in unearned premium 1,000 |
| Claim reported, estimate 5,000 | Claims incurred 5,000 | Outstanding claims 5,000 |
| Claim settled at 4,500 | Outstanding claims 5,000 | Bank 4,500; Claims incurred 500 |

**Example: broker on the same policy.** The customer pays the insurer directly. The broker never books premium as revenue.

| Event | Debit | Credit |
|---|---|---|
| Policy confirmed | Receivable from insurer 1,416 | Commission income 1,200; GST 216 |
| POSP share at 60% | Payout expense 720 | Payable to POSP 720 |
| Insurer statement matched, paid | Bank 1,416 (less tax deducted) | Receivable from insurer 1,416 |

**Commission reconciliation is the broker's biggest finance problem.** Each insurer sends statements in its own format. Match on policy and endorsement number, flag missing, short, duplicate and clawed-back lines, then release POSP payouts.

**Ind AS 117 (India's IFRS 17)** changes how insurers measure and present contracts. Reports say IRDAI set a [1 April 2026 start with one-year forbearance](https://taxguru.in/corporate-law/irdai-confirmed-ind-implementation-stakeholder-concerns.html) for some insurers. The usual design is a [separate subledger](https://www.bcg.com/publications/2023/ifrs-17-requires-new-data-technology-strategies) between source systems and the ledger. Do not build this yourself unless an insurer is paying for it.

### 8.4 Reinsurance (insurers)

The system holds treaty terms, decides how much of each policy is ceded, calculates the reinsurer's share of each claim, sends periodic listings (*bordereaux*) and [tracks money recoverable](https://sapiens.com/wp-content/uploads/2023/07/Ceded-Reinsurance-2023-Solutionscape-Sapiens-Reprint-1.pdf). Check capacity *before* binding a large risk. Notify reinsurers early on large claims, because late notice can jeopardise recovery.

---

## 9. What to build

### Recommendation: start with brokers and POSP networks

**Why**

- Brokers are the largest general insurance channel, and 771 held a valid licence at 31 March 2025 (IRDAI Annual Report 2024-25).
- 302 brokers sponsor 14.8 lakh POSPs, which is hard to run on spreadsheets.
- Their needs (CRM, POS, commission, finance) are close to a normal ERP. No reserving, actuarial or reinsurance is required for a direct broker.
- Insurers already have established core suites to choose from, and replacing one is a long, high-risk sale.

**What could prove this wrong**

- **Bima Sugam.** Policies sold there reportedly [carry no agent or broker commission](https://bfsi.eletsonline.com/bima-sugam-motor-insurance-launch/). Motor is live in beta since 15 December 2026, according to [Business Standard](https://www.business-standard.com/amp/finance/insurance/bima-sugam-to-offer-health-cover-by-january-end-term-life-from-march-126122201179_1.html), with health planned for end January. Another outlet's 23 December headline says March 2027 for health.
- **Commission caps.** IRDAI's September 2026 consultation proposes [hard limits](https://www.coverfox.com/news/irdai-proposes-changes-to-insurance-commissions-and-expense-limits/), including 5% for intermediaries on some new-vehicle covers. I found no final rule.
- **Competition.** I did not survey Indian broker software. Do this before committing.

Both policy changes squeeze retail motor more than group health and commercial lines, where advice and claims support matter. Favour those lines in the first version.

### Phases

| Phase | Scope | Ready when |
|---|---|---|
| 0. Discovery | 5-8 broker interviews; collect real statements, quotes and claim files | One signed pilot customer |
| 1. Foundation | Parties, users, roles, DOA engine, documents, audit log, workflow timers | An approval above limit routes correctly and is fully logged |
| 2. Broker core | Leads, quote comparison, policy register, endorsements, renewals | Pilot runs its renewal book on it |
| 3. Money | Commission rules, insurer statement matching, POSP payout, GST, ledger export | One month closes with every difference explained |
| 4. Distribution | POSP onboarding, training, exam, mobile POS, insurer quote APIs | A POSP goes from sign-up to paid commission |
| 5. Claims and group | Claims assistance, group member lists, CD balance, employer portal | An employer's monthly changes reconcile |
| 6. Expansion | MGA/TPA/insurer: rating, reserves, vendor payment, NHCX | Only with a paying client |

**Build:** policy register, commission engine, POSP management, DOA, timers. These are your value.
**Buy or integrate:** general ledger, payroll, payment gateway, e-sign, KYC, SMS/WhatsApp, OCR.

### Core entities for the first schema

```mermaid
erDiagram
  PARTY ||--o{ PARTY_ROLE : plays
  PARTY ||--o{ LEAD : raises
  LEAD ||--o{ QUOTE : receives
  QUOTE |o--o| POLICY : becomes
  INSURER ||--o{ PRODUCT : offers
  PRODUCT ||--o{ POLICY : defines
  POLICY ||--|{ POLICY_VERSION : has
  POLICY_VERSION ||--|{ COVERAGE : contains
  POLICY_VERSION ||--o{ INSURED_ITEM : covers
  POLICY ||--o{ CLAIM : has
  CLAIM ||--|{ EXPOSURE : splits
  EXPOSURE ||--o{ CLAIM_TRANSACTION : records
  POLICY ||--o{ COMMISSION_LINE : earns
  STATEMENT ||--o{ COMMISSION_LINE : settles
  SELLER ||--o{ POLICY : sells
```

Shared across all of these: `approval`, `document`, `task_timer`, `audit_event`, `journal_event`.

**Technical rules:** store money as exact decimals, never floating point. Post corrections as reversals, not edits. Separate tenants strictly. Version every rate, commission and DOA rule by effective date. Start with one modular application, not microservices.

---

## 10. Compliance checklist (India)

| Area | What the system needs | Status and source |
|---|---|---|
| Licence | Broker minimum capital ₹75 lakh direct, ₹4 cr reinsurance, ₹5 cr composite. A software vendor that does not solicit insurance would normally not need one; confirm with counsel | [IRDAI policyholder site](https://policyholder.gov.in/web/guest/requirements-for-license-as-a-broker) |
| Amended Insurance Act | Maximum penalty raised from ₹1 cr to ₹10 cr for insurers and intermediaries; MGAs named as intermediaries | In force 5 Feb 2026 per [Vinod Kothari](https://vinodkothari.com/2025/12/major-amendments-in-insurance-act-2025/) |
| Privacy (DPDP) | Consent, purpose, access and erasure requests, breach notice | Rules notified Nov 2025; most duties apply [18 months later](https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/), about May 2027 |
| Cyber security | Incident report within 6 hours, log retention, audits, access control | Covers [insurers and intermediaries](https://www.deloitte.com/in/en/services/consulting/services/risk-regulatory-forensic/irdai-tightens-cyber-net.html); 2026 guidelines reportedly replaced the 2023 version |
| Broker outsourcing | 2018 rules restrict outsourcing of broker functions; check how this affects a SaaS contract | [Tuli & Co](https://www.legal500.com/intelligence/india/insurance/brokers-regulations-2018-significant-changes-and-impact) (2018, may be amended) |
| Electronic policies | Issue to e-insurance accounts through repositories | 2.03 crore accounts at March 2025, IRDAI Annual Report |

Health data deserves the strictest treatment: field-level encryption, need-to-know access, and a log of every view.

---

## 11. Unverified points to check before building

1. **Broker premium handling:** whether a broker may collect premium, segregated account rules and remittance time. I could not open the regulations. Section 64VB(4) names agents, not brokers.
2. **POSP product list and sum-insured limits.** I found no reliable current figure.
3. **Record retention periods** and data-localisation requirements for brokers.
4. **DPDP exact dates** and the 2026 cyber guideline text.
5. **The four-section motor circular** and long-term third-party policy terms.
6. **Bima Sugam integration:** whether brokers get any role, and the API terms.
7. **Final commission rules,** if issued after the consultation closed in October 2026.
8. **Cashless and turnaround rules:** confirm no amendment since the 2024 circulars.

## 12. Decisions needed from you

1. **Customer type:** broker, insurer, MGA, TPA or corporate agent?
2. **Country:** India only, or others too?
3. **First line of business:** motor, group health or commercial?
4. **Product or project:** software sold to many clients, or a system for one company?
5. **Base:** custom build, or extend an ERP such as Odoo or ERPNext?
