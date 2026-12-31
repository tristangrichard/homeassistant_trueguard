# Security policy

## Supported versions
Only the [latest release](https://github.com/tristangrichard/homeassistant_trueguard/releases/latest)
gets security fixes. Please check that the problem is still there in that
version before you report it.

## Reporting a vulnerability
**Do not open a public issue.** Use the
[private report form](https://github.com/tristangrichard/homeassistant_trueguard/security/advisories/new)
instead. Only you and the maintainer can see the report.

Please include:

- the versions of the integration and Home Assistant, and the panel version you chose
- what someone could do with the problem, and what access they need first
- how to reproduce it

Leave out passwords, PIN codes, and account numbers.

This is a spare-time project, so there is no promised response time. When a fix
is released, the report can be published as a security advisory, with credit to
you if you want it.

## Known limits
These come from how the panels work and are not vulnerabilities in the
integration:

- Push reports from the panel are not encrypted. The integration only accepts
  connections from the panel's own IP address, so keep the panel and Home
  Assistant on a trusted network.
- Encrypted reporting (`/SES`) is not supported.

Problems in the panel itself should be reported to its manufacturer or seller.
