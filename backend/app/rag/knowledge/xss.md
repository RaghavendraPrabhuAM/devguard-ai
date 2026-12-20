---
source: OWASP Cheat Sheet Series
title: Cross Site Scripting Prevention
url: https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html
agents: security
cwe: CWE-79
---
## What XSS is
Cross-site scripting lets an attacker run JavaScript in another user's browser by getting untrusted data rendered as HTML or script. The script runs with the victim's session, so it can read data, perform actions as the user, or steal tokens kept in `localStorage`.

## Output encoding by context
Encode data for the context it is placed in: HTML-entity encode in element content, attribute-encode inside quoted attributes, JavaScript-encode inside script blocks, and URL-encode in query parameters. Template engines such as Jinja2 (with autoescape on) and React's JSX encode text by default; XSS usually appears where that default is bypassed.

## Dangerous sinks
In React, `dangerouslySetInnerHTML` renders raw HTML; only pass it HTML that went through a sanitiser such as DOMPurify. In plain DOM code avoid `innerHTML`, `outerHTML`, `document.write` and `insertAdjacentHTML` with untrusted data; use `textContent` instead. In Jinja2, `|safe` and `Markup()` disable escaping. `href`/`src` attributes built from user input must be checked for `javascript:` URLs.

## Defence in depth
Add a Content-Security-Policy that disallows inline scripts, set `HttpOnly` on session cookies, and keep tokens out of places scripts can read where possible.
