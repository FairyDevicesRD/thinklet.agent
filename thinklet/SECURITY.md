# Security Policy

## Reporting a vulnerability

Please do **not** open a public issue for security problems.
Report them privately through GitHub's **"Report a vulnerability"** button
(the repository's **Security** tab → **Advisories**).

Include the affected version or commit, steps to reproduce, and the impact you expect.

## Scope and known design assumptions

- The app talks to `thinklet.agent.server` over a WebSocket and sends the device token in the `Authorization`
  header. With a `ws://` URL the traffic (including the token) is **not encrypted**, so use `ws://` only on a
  **trusted local network**. `wss://` (TLS) is also supported.
- The app permits cleartext traffic to any host (see `network_security_config.xml`); the destination is whatever
  `server_url` is set to.
- Never commit `local.properties`, `agent_config.json`, device tokens, or GitHub tokens.
