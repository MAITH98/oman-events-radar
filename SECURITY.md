# Security

## Reporting

Please report vulnerabilities privately through GitHub's "Report a vulnerability" (Security tab) rather than a public issue.

## How the radar protects itself

- **Untrusted URLs.** Submitted and discovered links are untrusted. The fetcher only allows `http`/`https`, rejects URLs with credentials, resolves the host and refuses private, loopback, link-local, reserved and multicast addresses (e.g. `127.0.0.1`, `10.0.0.0/8`, `169.254.169.254`), and repeats that check on every redirect (max 5).
- **Limits.** Responses are capped at 5 MB. Each socket wait times out after 25 s (one retry at 50 s for slow sites) and a whole download must finish within 3× that wait, so a site that trickles bytes cannot stall the daily run. Per-host delays and `robots.txt` are honoured; a `Crawl-delay` is capped at 30 s so one site cannot stall the run.
- **No code execution.** Fetched content is parsed as text/JSON/XML only. The web page renders event data with `textContent` (never `innerHTML`) and only links `http(s)` URLs.
- **Spreadsheet and calendar output.** Cells in `events.csv` that would start a formula (`= + - @`) are prefixed with `'`; URLs in `events.ics` / `posts.ics` are stripped of control characters, so scraped text cannot run in a sheet or inject calendar lines.
- **Webhook.** The ERP webhook only posts to an `https` URL on a public address and never follows a redirect (the signed payload is not re-sent anywhere else). Payloads are signed with HMAC-SHA256 over `timestamp + "." + body` (`X-Radar-Timestamp`, `X-Radar-Signature`). If a URL is set without a secret, nothing is sent. The URL and secret are GitHub Actions secrets — never commit them.
- **Daily job.** The GitHub workflow is three jobs with the least permission each: only the fetch job can write to the repository, the website build (which runs third-party npm code) is read-only and keeps no token, and only the deploy job can publish to Pages. Actions are pinned to commit SHAs.
- **Data.** Only public event facts are stored. Do not add personal contact details to any file in this repository.

## Network isolation

The fetcher resolves each host once, refuses it if any answer is not a public address, and then connects to that
checked address (TLS is still verified against the real host name), so a DNS answer that changes between the check
and the connection (DNS rebinding) cannot steer it to an internal address. The scheduled job runs on GitHub-hosted
runners with no access to internal Nahj systems. Self-hosted deployments (for example inside an ERP network) should
still run the radar in an isolated network segment with outbound-only internet access, as defence in depth.
