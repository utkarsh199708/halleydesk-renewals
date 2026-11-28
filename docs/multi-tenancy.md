# Tenant configuration

`app/data/tenants.json` contains three synthetic tenant profiles: the existing
`demo` tenant and two synthetic OEM tenants. Each profile selects a broker name,
brand, dealer group, insurer panel, dealer list, vehicle catalogue, and mock
renewal feed. The demo profile continues to point at the existing data files.

Requests without a tenant header use `demo`. A shared local instance can select
one of the configured profiles with `X-Tenant-ID: orchid-mobility` or
`X-Tenant-ID: cedar-auto`. Set `RENEWALS_TENANT_ID` to pin an instance to one
tenant; requests naming a different tenant then receive 404. Unknown tenant ids
also receive 404 and never fall back to demo.

Each tenant gets its own SQLite file. The demo keeps `var/renewals.db`; other
tenants use `var/tenants/<tenant-id>.db`. With an explicit `RENEWALS_DB_PATH`,
the tenant id is added to the filename for non-demo tenants. The SQLite
`application_id` binds a database file to its tenant, and `db.connect()` rejects
a file whose identity does not match the active request scope. All application
queries run on that scoped connection, including settings, audit, renewals,
messages, payments, policies, and adapter outbox records.
Each synthetic tenant also keeps its generated signing secret under its own
`var/tenants/<tenant-id>/` directory. When `RENEWALS_SECRET` is set, the demo
tenant signs with it as it is and every other tenant signs with a key derived
from it and the tenant id, so a pay link, policy link, access cookie or signed
payment event made for one tenant never verifies in another.

`RENEWALS_PARTNER_NAME` renames the broker of the deployment's own tenant only:
the pinned tenant, or `demo` when the instance is not pinned. The other tenants
keep the broker name from the registry.

On an instance that is not pinned, a link opened without the tenant header (a
pay link or policy link in a customer's browser) is checked in the `demo`
scope, so a synthetic tenant's link is refused there rather than opening a demo
record. Customer links for a synthetic tenant work on a pinned instance, or
behind an ingress that sets `X-Tenant-ID` for that tenant's host.

The two synthetic profiles have separate insurer panels, vehicle catalogues,
dealer groups, dealers, and renewal feeds. Those records are sample data only.
The default demo feed, panel, and conversation flow are unchanged.

For a shared hosted instance, upstream authentication must map each signed-in
account to a tenant and overwrite `X-Tenant-ID`; do not pass through a
client-supplied tenant header. Pin one-tenant deployments with
`RENEWALS_TENANT_ID`.
