# Security policy

*[Version française](./docs/fr/SECURITY.md)*

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| Pre-releases published before 0.1.0 | No |

## Report a vulnerability

Report a vulnerability privately through GitHub's private vulnerability
reporting: on the repository's **Security** tab, choose **Report a
vulnerability**, or open
<https://github.com/RuleLabs/sinmonto/security/advisories/new>.

Do not report a vulnerability in a public issue, pull request or discussion.

A useful report gives the affected version, the problem and its impact, the
smallest code that reproduces it, and the Python version and platform.

## What to expect

The project has a single maintainer. Reports are handled on a best-effort
basis, without a guaranteed response time. A confirmed vulnerability is fixed
in a `0.1.n` release and described in a GitHub security advisory.

## Scope

The scope is the published `sinmonto` package.

Rule conditions and actions are application code: the engine runs them in the
same process and does not sandbox them. Evaluating rules from an untrusted
source is therefore outside the scope of this policy, and so is the executor
that applies the returned effects, which belongs to the application.
