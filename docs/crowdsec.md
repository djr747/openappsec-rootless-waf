# CrowdSec NGINX bouncer

This image includes CrowdSec's NGINX Lua bouncer. It checks client IPs against an operator-managed CrowdSec Local API (LAPI) and returns the configured remediation response before a banned request reaches its upstream. The image does not run CrowdSec's detection engine or LAPI; deploy and operate those separately.

## Configuration model

open-appsec and CrowdSec use separate configuration inputs:

- open-appsec follows the combined Docker image's local-policy model. Copy `examples/appsec/local_policy.yaml` to `deployment/appsec/local_policy.yaml`; Compose mounts that private copy read-only at `/ext/appsec/local_policy.yaml`, and sets `autoPolicyLoad: "true"`. Edit the private deployment copy and redeploy/apply it; the agent loads it automatically.
- CrowdSec's NGINX bouncer reads an environment-style configuration file at `/etc/crowdsec/bouncers/crowdsec-nginx-bouncer.conf`. Compose mounts this file read-only. The NGINX Lua integration is included in the image, while route-specific NGINX files remain separate under `deployment/nginx/conf.d`.

So the open-appsec method is the same declarative local-policy method. CrowdSec adds its own bouncer configuration because it is a separate component.

## Prepare a private bouncer configuration

1. Ask the administrator of the CrowdSec LAPI for the reachable LAPI URL and a bouncer API key created for this bouncer. Do not use a machine enrollment key or commit the API key.
2. Copy `examples/crowdsec/crowdsec-nginx-bouncer.conf.example` to the private secret directory named by `WAF_SECRET_ROOT`. The supplied VM runbook uses `/home/waf-runtime/.config/waf/secrets/crowdsec-nginx-bouncer.conf`; another deployment may choose a different absolute host-only path.
3. Set `API_URL` and `API_KEY` to the operator-provided values. Keep `SSL_VERIFY=true` when using HTTPS with a certificate trusted by the image. The example selects stream mode, which periodically retrieves decisions; live mode instead checks the LAPI for each request. Keep `RET_CODE=403` for an HTTP deny response.
4. Set `WAF_CROWDSEC_CONFIG_PATH` in the private deployment `.env` file to the absolute path of that file. The supplied `examples/deployment/compose.yaml` mounts it read-only at the bouncer's required path.
5. Restrict host-side file access so unrelated host users cannot read the API key, while ensuring the mapped container UID 65532 can read it. Rootless Docker UID mappings vary by host; verify readability through the actual rootless deployment rather than making the key world-readable.
6. Validate the Compose expansion and NGINX configuration before rollout. Then make a known test decision in the LAPI for a test client address, send a request through the WAF using that source address, and confirm the response is 403 and the request is absent from the upstream access log. Remove the test decision afterward.

Do not expose the LAPI to the public internet for this integration. Permit only the WAF's application network path to reach the LAPI, and use TLS with certificate verification when the LAPI is reached over an untrusted network.

## Validation in this repository

`tests/crowdsec/run.sh` exercises the shipped NGINX Lua bouncer with the custom image and an external-only LAPI fixture. It verifies a banned trusted client receives 403 before the origin, an allowed client reaches the origin, and an untrusted forwarded-IP header cannot impersonate the banned client. CI runs this test under rootless Docker against the exact image artifact built by the same workflow. The same script also passed locally on 2026-12-28 against exact image `sha256:b5dff2d3252a3c6e36a202230b2ebfc9ca4b3c5db1e547dcfad494392652bf38`.

Local execution of that script requires rootless Docker. The test deliberately fails on a rootful daemon. It does not connect to a production LAPI or validate an operator's network, key, or certificate configuration.

## References

- [CrowdSec NGINX bouncer](https://docs.crowdsec.net/u/bouncers/nginx/)
- [open-appsec local policy with Docker](https://docs.openappsec.io/getting-started/start-with-docker/configuration-using-local-policy-file-docker)
- [open-appsec Docker Compose deployment](https://docs.openappsec.io/getting-started/start-with-docker/deploy-with-docker-compose)
