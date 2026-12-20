---
source: OWASP Cheat Sheet Series
title: Server Side Request Forgery Prevention
url: https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
agents: security
cwe: CWE-918
---
## The risk
SSRF happens when the server fetches a URL that a user controls. Attackers point it at internal services (`http://localhost:6379`, admin panels, databases) or at cloud metadata endpoints such as `http://169.254.169.254/` to steal credentials. Calls like `requests.get(user_url)`, `httpx.get(...)`, `urllib.request.urlopen(...)` or `fetch(userUrl)` on the server are the usual sinks.

## Prevention
Prefer an allow-list of exact hosts the feature needs. If arbitrary URLs are a product requirement, resolve the host name, reject private, loopback, link-local and multicast addresses (check every resolved IP, IPv4 and IPv6), allow only `http`/`https`, disable automatic redirects or re-validate each redirect target, and set short timeouts and response size limits. Run the fetcher with no credentials and, ideally, in a network segment without access to internal services. On AWS, require IMDSv2 so a simple GET cannot read instance metadata.
