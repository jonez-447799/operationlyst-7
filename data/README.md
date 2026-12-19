# data/

Runtime stores that the server writes while it runs: pilot requests (leads), plant
workspaces, founder billing details, alert logs, audit events, import runs and funnel
analytics.

They hold personal data (lead names, emails, phone numbers) and bank details, so
`data/*.json` is git-ignored and must never be committed. Each store creates its file
with safe defaults on first use, so a fresh checkout needs nothing here.

Keep production copies on the server's own disk or in a managed store, and back them
up there, not in git.
