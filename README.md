# Broker desk

Software for running an insurance brokerage: clients, quotes, policies, renewals, claims, commission and POSP payouts. One installation serves one brokerage.

The background research is in [docs/research/insurance-platforms-deep-dive.md](docs/research/insurance-platforms-deep-dive.md).

## Run it on your computer

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py migrate
python manage.py load_demo
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in as `admin`, `manager`, `accounts` or `sales`. The password is `demo-pass-1`. Demo data is invented and loads only in development or demo mode.

Run the tests with `python manage.py test --parallel`.

## Put a free demo online

See [docs/free-demo.md](docs/free-demo.md). It takes a few clicks on PythonAnywhere and is for made-up data only.

## How work flows

1. Add a **client**, then a **lead**.
2. Add **quotes** from insurers and compare them.
3. When the insurer has issued the policy, choose **Record policy** on the winning quote.
4. Mid-term changes and cancellations are added as entries. The original policy is never edited.
5. Policies ending within 60 days appear under **Renewals**.
6. **Claims** show what the insurer must do next and by when.
7. Upload each insurer's **commission statement** as CSV (`policy_number,amount`).
8. Request a **POSP payout**. A second person with enough authority approves it.

## Rules built in

- Cover cannot start before the premium is paid.
- An expired quote cannot become a policy.
- A POSP who has not passed the exam cannot be put on a sale.
- Commission rate and POSP share are copied onto the policy at issue, so later changes do not affect it.
- POSPs are paid only from commission already received. Overpayments by an insurer are held back, and clawbacks reduce the next payout.
- Nobody can approve a payout they requested, or one above their limit.
- Actions on clients, leads, policies, claims and money are logged under **History**.

Claim deadlines (surveyor in 24 hours, survey report in 15 days, decision in 7 days, non-cashless health claim in 15 days) come from a law-firm summary of IRDAI's 2024 rules. Confirm them before relying on them. They are in `Claim.deadline` in `broker/models.py`.

## Roles

| Role | Can do |
|---|---|
| Sales | Clients, leads, quotes, policies, renewals, claims |
| Accounts | Sales, plus commission, POSPs, requesting payouts, history |
| Manager | Accounts, plus approving payouts up to a limit (₹50,000 to start), insurers and commission rates |
| Admin | Everything, including users and approval limits |

For a real installation run `python manage.py setup_roles`, then `python manage.py createsuperuser`. Tick "Staff status" for managers so they can open Settings.

## Documents

Files can be attached to clients, leads, policies and claims. A client's page shows all of them together. PDF, JPG, PNG, Word and Excel files are accepted, up to 10 MB each. The contents are checked, so a renamed program or a file with macros is refused. Files are not scanned for viruses.

Files are kept in `private_files/` (change it with `DJANGO_MEDIA_ROOT`) and can only be opened by signed-in staff. **Never let the web server serve this folder directly, and include it in backups along with the database.** Files are not encrypted by the tool, so use an encrypted disk.

Only managers and admins can delete a document. Deleting is permanent. Adding, opening and deleting are logged under History.

## Group health

Open **Groups** and choose an employer.

1. Upload everyone covered at the start of the policy as the opening list, with premium 0. For a renewed policy, use **Copy last year's members**.
2. Each month, upload HR's joiners and leavers as CSV. Every row is checked, and one bad row stops the whole file. When an employee leaves, their family is added to the list automatically.
3. Download the file, send it to the insurer, and mark it as sent.
4. When the insurer replies, tick any declined rows and enter the premium charged. Members, policy premium, expected commission and the employer's cash deposit update together.
5. Use **Compare with insurer** to find people missing from the insurer's list or still on it by mistake.

File columns: `action` (add or remove), `employee_id`, `name`, `relation`, `date_of_birth`, `effective_on`. Dates are DD/MM/YYYY. The effective date is a joiner's first day or a leaver's last day of cover. Birth date may be blank for leavers.

Only Accounts and Managers can record deposits. Downloads of member data are logged under History.

## Renewal reminders

Clients who agreed to be contacted and have an email address are written to 60, 30, 15, 7 and 1 days before a policy ends. Reminders stop once the policy is renewed, cancelled, or its renewal is marked lost. Policies shorter than 90 days are skipped.

Nothing is sent until this command runs, so schedule it once a day. It never sends the same reminder twice, retries failed ones, and sends only the latest if days were missed.

```bash
python manage.py send_renewal_reminders
```

Add `--dry-run` to list who would be emailed. In development, emails are printed to the terminal. For real sending set `BROKERAGE_NAME`, `BROKERAGE_PHONE`, `EMAIL_HOST`, `EMAIL_PORT` (587), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` and `EMAIL_FROM`.

`EMAIL_FROM` must be a mailbox someone reads: clients reply there to renew or to opt out. When a client replies STOP, edit the client and untick the contact consent box.

The **WhatsApp** button on the Renewals page opens WhatsApp with the message written; a person presses send. The tool records that it was opened, not that it was sent.

## Before real use

Set `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`, leave `DJANGO_DEBUG` unset, serve over HTTPS behind a proper web server, and move from SQLite to PostgreSQL with backups. The free demo does not do this, so it is not suitable for real clients.

Not built yet: automatic SMS/WhatsApp messages, live insurer quotes, GST and TDS on commission, and accounting export.
