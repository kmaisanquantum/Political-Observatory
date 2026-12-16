"""Helpers for running under Coolify.

Coolify injects the public hostname of a service as environment variables
(`COOLIFY_FQDN`, `COOLIFY_URL`, and the per-service `SERVICE_FQDN_*` /
`SERVICE_URL_*` variants). Reading them means a deployment works even when the
operator forgets to repeat the domain in `DJANGO_ALLOWED_HOSTS`, which otherwise
shows up as a 400 "DisallowedHost" on every request and a failed health check.

Kept free of Django imports: `config/settings.py` imports this before Django is
configured.
"""
HOST_VARIABLES = ("COOLIFY_FQDN", "COOLIFY_URL", "SERVICE_FQDN_WEB", "SERVICE_URL_WEB")


def coolify_hosts(environ):
    """Hostnames Coolify published for this service, in a stable order."""
    hosts = []
    for key in HOST_VARIABLES:
        raw = (environ.get(key) or "").strip()
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            if "://" in part:
                part = part.split("://", 1)[1]
            host = part.split("/", 1)[0]
            if host and host not in hosts:
                hosts.append(host)
    return hosts


def coolify_origins(hosts, scheme="https"):
    return [f"{scheme}://{host}" for host in hosts]
