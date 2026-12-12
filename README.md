# Enterprise MCP Registry

A Git-backed template for cataloging agents, MCP gateways, MCP servers, backend APIs, tools, and access grants. YAML files describe approved configuration. A validator checks the catalog and a compiler produces a versioned JSON snapshot for each environment.

The examples use synthetic identities, non-resolving `example.invalid` endpoints, and placeholder image digests. The template is a control-plane prototype. The workflow validates and compiles configuration locally and in GitHub Actions.

## Repository layout

| Path | Purpose |
|---|---|
| `registry/agents/` | Agent ownership, environment, and the principal a runtime can map to the agent |
| `registry/gateways/` | Gateway ownership, endpoint, environment, and MCP transport |
| `registry/mcp-servers/` | MCP servers, environment endpoints, pinned images, and deployment approval |
| `registry/apis/` | Backend owners, OpenAPI references, and authentication methods |
| `registry/tools/` | Tool names, ownership, backend references, read/write classification, and data classification |
| `registry/grants/` | Agent-to-tool access, gateway or direct route, limits, and approval requirements |
| `contracts/` | Example MCP input and output JSON Schemas |
| `schemas/` | Schema for registry records |
| `scripts/registry.py` | Validation and snapshot compilation |
| `tests/` | Positive and negative checks for the compiler and grant rules |
| `.github/workflows/registry.yml` | Read-only CI on pull requests and pushes to `main` |

## Try it

Use Python 3.12. These commands work in Windows PowerShell from the repository root. You can run the validator and compiler without Docker, cloud access, or credentials after installing the Python dependencies.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/registry.py validate
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/registry.py compile --environment dev --output dist/dev.json
.\.venv\Scripts\python.exe scripts/registry.py compile --environment prod --output dist/prod.json
```

On Linux or macOS, use `python3.12 -m venv .venv` and replace the Windows interpreter path with `.venv/bin/python`.

### Read the production snapshot

```powershell
$prod = Get-Content dist/prod.json -Raw | ConvertFrom-Json
$prod.snapshot_id
$prod.agents.'support-agent'.tools | Select-Object name, endpoint, via
$prod.gateways.'prod-internal'.policies | ConvertTo-Json -Depth 8
```

The production agent sees only `incidents-mcp.get_incident_summary` via `prod-internal`. The published name maps to `get_incident_summary` on `incidents-mcp`. The pending production telemetry deployment does not receive an approved workload or route.

The development snapshot shows two other paths. `operations-agent` gets a direct connection to `telemetry-mcp` for `get_service_health`, and a gateway route to `incidents-mcp.add_incident_note` with a required per-invocation approval. The compiler emits that requirement as data.

## Add a server or grant

1. Add or reference the backend API record, add the MCP server with a pinned image, and declare each exposed tool and its contract. Use the object ID as the filename.
2. Open a PR with the intended environment and grant. Route review to the service and data owners using your organization's repository controls. Write access requires an explicit approval check.
3. Validate and compile the candidate configuration in CI. With real infrastructure, deploy the approved candidate in a test environment and compare its live `tools/list` to the reviewed definitions. Exercise an allow and a deny case before promotion.
4. Distribute the approved snapshot to consumers using your deployment process. Monitor which revision they loaded and provide a revocation path that can meet your organization's latency requirements.

The official MCP Registry can be an upstream discovery source for external servers. This repository's YAML is an organization-specific format. A public `server.json` can inform a server record while environment approvals and access grants stay in your internal catalog.

## Runtime integration points

| Consumer | What it uses | What the implementation must do |
|---|---|---|
| Deployment controller | `approved_workloads` | Deploy an approved image digest to the right environment, check readiness and expose the expected endpoint. |
| Agent host | Its single entry under `agents` | Connect to the specified endpoint and expose the listed tools. Distribute this scoped entry to the host. |
| Gateway | Its single entry under `gateways` | Authenticate the caller, check the matching grant before routing, enforce limits and approvals, and map the published name to the native tool. |
| Direct MCP server | Its single entry under `direct_servers` | Apply the same policy checks when a gateway is absent. |

The complete snapshot is a platform artifact. It contains internal upstream URLs and mappings. A production distributor should send each consumer only its relevant section. A runtime should map the principal from verified identity and recheck grants on each invocation. Where permission depends on the resource, the adapter or backend must also authorize the specific object. Configure a distributed rate limiter if a quota spans replicas. For writes, approval should bind the caller, tool, and exact arguments and expire according to policy.

The snapshot identifier covers the complete compiled configuration. Each tool also has a digest of its input and output schemas using a deterministic JSON encoding for this template. A production drift check can additionally compare the live description, annotations, and any other approved metadata. Schema digests in this repository are specific to the compiler encoding.

The sample has no deployment provider, gateway adapter, OAuth setup, live discovery, or runtime enforcement. It emits the data those components need. The `approval` field in a server deployment is the reviewed release state. The `requires_approval` field on a grant is a runtime condition for a particular invocation.

## Using the registry at enterprise scale

The sections below describe one way to run this catalog as a shared platform service for many teams. The YAML, commands, and queries were checked against the compiler in this repository. Team names, endpoints, and digests are synthetic.

### Operating model

| Role | Owns | Typical change |
|---|---|---|
| Platform team | `schemas/`, `scripts/`, `registry/gateways/`, CI | Gateway endpoints, compiler rules, new record kinds |
| Service team | `registry/apis/`, `registry/mcp-servers/`, `registry/tools/`, `contracts/` for its own services | New server, new image digest, new tool, contract change |
| Agent team | `registry/agents/` and the grants it requests | New agent, request for access to a tool |
| Data or service owner | Approval of grants that touch their tools | Review of a grant pull request |
| Security or risk | Write tools, `restricted` data, production promotion | Second approval on high-risk changes |

Every record has an `owner`, so the catalog itself answers "who do I ask?". Git history answers "who approved this, and when?".

### Repository controls

Protect `main` and require the `validate` job from `.github/workflows/registry.yml` as a status check. Then route reviews with a `CODEOWNERS` file. GitHub uses the last matching pattern, so put specific paths after general ones:

```text
# .github/CODEOWNERS
*                                         @your-org/mcp-platform
/schemas/                                 @your-org/mcp-platform
/scripts/                                 @your-org/mcp-platform
/registry/gateways/                       @your-org/mcp-platform

/registry/apis/incidents-api.yaml         @your-org/incident-management
/registry/mcp-servers/incidents-mcp.yaml  @your-org/incident-management
/registry/tools/get-incident-summary.yaml @your-org/incident-management
/registry/tools/add-incident-note.yaml    @your-org/incident-management @your-org/security-review
/contracts/*incident*                     @your-org/incident-management

/registry/agents/support-agent.yaml       @your-org/support-engineering
/registry/grants/support-*                @your-org/support-engineering @your-org/incident-management
```

A grant then needs approval from both the agent team and the tool owner. Add the security team to paths that hold write tools or `restricted` data. Turn on "Require review from Code Owners" in the branch protection rule so these reviews are enforced rather than suggested. Keep credentials out of the repository: records hold identities and endpoints, and secrets stay in the platform's secret store.

### Example: onboard a new MCP server

The change-management team wants to expose a read-only change lookup, and the production support agent needs it during incidents. One pull request adds five files.

`registry/apis/changes-api.yaml` describes the backend:

```yaml
kind: API
id: changes-api
owner: change-management
description: Change requests and their approval state.
contract_url: https://contracts.example.invalid/openapi/changes.json
authentication: oauth2-workload-identity
```

`registry/mcp-servers/changes-mcp.yaml` pins the image per environment. The production deployment starts as `pending`:

```yaml
kind: MCPServer
id: changes-mcp
owner: change-management
description: Read-only MCP adapter for the Changes API.
transport: streamable-http
deployments:
  dev:
    endpoint: https://changes-mcp.dev.example.invalid/mcp
    image: registry.example.invalid/mcp/changes@sha256:5555555555555555555555555555555555555555555555555555555555555555
    approval: approved
    allow_direct: false
  prod:
    endpoint: https://changes-mcp.prod.example.invalid/mcp
    image: registry.example.invalid/mcp/changes@sha256:6666666666666666666666666666666666666666666666666666666666666666
    approval: pending
    allow_direct: false
```

`registry/tools/get-change-status.yaml` declares the tool and classifies it:

```yaml
kind: Tool
id: get-change-status
owner: change-management
description: Returns the state and planned window of one change request.
server: changes-mcp
api: changes-api
name: get_change_status
operation: read
data_classification: internal
environments: [dev, prod]
contract: contracts/get-change-status.json
```

`contracts/get-change-status.json` holds the reviewed input and output schemas:

```json
{
  "inputSchema": {
    "type": "object",
    "properties": {"change_id": {"type": "string", "pattern": "^CHG-[0-9]{4,12}$"}},
    "required": ["change_id"],
    "additionalProperties": false
  },
  "outputSchema": {
    "type": "object",
    "properties": {
      "change_id": {"type": "string"},
      "state": {"enum": ["draft", "scheduled", "implementing", "closed"]},
      "window_start": {"type": "string", "format": "date-time"}
    },
    "required": ["change_id", "state"],
    "additionalProperties": false
  }
}
```

`registry/grants/support-change-status.yaml` requests access for the agent:

```yaml
kind: Grant
id: support-change-status
owner: support-engineering
description: Lets the production support agent see change status during incidents.
agent: support-agent
tool: get-change-status
environment: prod
via: prod-internal
requires_approval: false
rate_limit:
  requests_per_minute: 20
```

While the production deployment is `pending`, CI rejects the grant:

```text
Registry error: support-change-status: deployment is not approved
```

This is intended. Ship the server and tool first, test them in `dev`, then promote.

### Example: promote to production

Promotion is a one-line pull request that the service owner and the security reviewer approve:

```diff
   prod:
     endpoint: https://changes-mcp.prod.example.invalid/mcp
     image: registry.example.invalid/mcp/changes@sha256:6666666666666666666666666666666666666666666666666666666666666666
-    approval: pending
+    approval: approved
     allow_direct: false
```

After it merges, the grant validates, the production snapshot gets a new `snapshot_id`, and `prod-internal` gains the route `changes-mcp.get_change_status`. A new image version follows the same path: change the digest, test in `dev`, and approve it for `prod`.

### Example: revoke access or retire a server

- **Remove one agent's access.** Delete the grant file. The next snapshot drops the route policy for that agent, and the default policy is `deny`.
- **Retire a server.** Delete its grants first, then set `approval: retired` on the deployment. The validator refuses a retired or pending deployment that still has grants, so access cannot silently outlive the server.
- **Emergency revocation.** Use the same pull request flow with a short-lived exception to the review rule. Measure how long consumers take to load the new snapshot, because that time is your real revocation latency.

### Guardrails the compiler enforces

These checks run on every pull request. A change that breaks one of them cannot merge while the status check is required.

| Rule | Example error |
|---|---|
| A write tool needs a per-invocation approval | `operations-incident-note: write tools require an approval check` |
| A grant targets only an approved deployment | `support-change-status: deployment is not approved` |
| Agent, tool, and gateway share the grant's environment | `...: gateway is outside the grant environment` |
| A direct route needs `allow_direct: true` on the deployment | `...: direct access is disabled for incidents-mcp` |
| References resolve, and IDs match filenames | `...: unknown Tool 'get-change-status'` |
| Images are pinned by digest | Schema error on `deployments.prod.image` |
| One grant per agent, tool, and environment | `...: duplicate agent/tool grant for prod` |

### Audit queries

The compiled snapshot answers common review questions without reading every YAML file. Compile first, then run these queries in PowerShell.

Which tools can write, and through which gateway?

```powershell
$s = Get-Content dist/dev.json -Raw | ConvertFrom-Json
foreach ($g in $s.gateways.PSObject.Properties) {
  foreach ($r in $g.Value.routes.PSObject.Properties) {
    if ($r.Value.operation -eq 'write') {
      [pscustomobject]@{ gateway = $g.Name; tool = $r.Name; server = $r.Value.server }
    }
  }
}
```

Which agent can call what, and under which limits?

```powershell
@($s.gateways.PSObject.Properties.Value.policies) +
@($s.direct_servers.PSObject.Properties.Value.policies) |
  Select-Object agent, tool, requires_approval,
    @{ n = 'rpm'; e = { $_.rate_limit.requests_per_minute } } |
  Format-Table
```

For the sample `dev` snapshot, the second query prints:

```text
agent            tool                            requires_approval rpm
-----            ----                            ----------------- ---
operations-agent incidents-mcp.add_incident_note              True   5
operations-agent get_service_health                          False  30
```

Change `operation -eq 'write'` to `data_classification -eq 'restricted'` to list access to sensitive data. Run the same queries on two snapshots to review what a pull request changes.

### Distribute scoped configuration

The full snapshot contains every internal upstream URL. Each consumer should receive only its own section. This loop writes one file per gateway, and you can repeat the pattern for `agents` and `direct_servers`:

```powershell
$s = Get-Content dist/prod.json -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force dist/scoped | Out-Null
foreach ($g in $s.gateways.PSObject.Properties) {
  [ordered]@{
    snapshot_id    = $s.snapshot_id
    environment    = $s.environment
    default_policy = $s.default_policy
    gateway        = $g.Name
    config         = $g.Value
  } | ConvertTo-Json -Depth 20 | Set-Content "dist/scoped/gateway-$($g.Name).json"
}
```

A release job on `main` can compile both environments and hand the files to your delivery system: a configuration store, a signed OCI artifact, or a GitOps repository that your gateways watch. Here is a minimal GitHub Actions job that keeps the compiled snapshots as build artifacts:

```yaml
  release:
    if: github.ref == 'refs/heads/main'
    needs: validate
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v6
        with:
          persist-credentials: false
      - uses: actions/setup-python@v6
        with:
          python-version: '3.12'
      - run: python -m pip install -r requirements.txt
      - run: python scripts/registry.py compile --environment dev --output dist/dev.json
      - run: python scripts/registry.py compile --environment prod --output dist/prod.json
      - uses: actions/upload-artifact@v4
        with:
          name: registry-snapshots
          path: dist/*.json
```

Consumers should report the `snapshot_id` they loaded. Comparing it with the latest release shows who is running stale policy.

### Enforce the snapshot in a gateway

The repository emits data. It does not ship a gateway. A gateway adapter that consumes its scoped entry typically follows this order on each `tools/call`:

```python
def authorize(config, verified_principal, published_tool, arguments, approval):
    route = config["routes"].get(published_tool)
    policy = next(
        (p for p in config["policies"]
         if p["tool"] == published_tool and p["principal"] == verified_principal),
        None,
    )
    if route is None or policy is None:
        return deny("no grant")                      # default_policy is deny
    if not rate_limiter.allow(policy["grant"], policy["rate_limit"]["requests_per_minute"]):
        return deny("rate limit")
    if policy["requires_approval"] and not approval.covers(verified_principal, published_tool, arguments):
        return deny("approval required")
    return forward(route["upstream"], route["upstream_tool"], arguments)
```

Take `verified_principal` from the authenticated identity, such as a SPIFFE ID or a workload token. Never take it from a value the caller supplies. Validate `arguments` against the contract before you forward them.

### Detect drift

Each route carries `contract_sha256`, a digest of the reviewed schemas. A scheduled job can call `tools/list` on each approved workload, digest the live `inputSchema` and `outputSchema` with the same encoding as `sha256()` in `scripts/registry.py`, and alert when the digests differ. Drift means the running server no longer matches what owners reviewed. Treat it like a failed deployment check.

### Growing the catalog

- **More environments.** Add the name to `ENVIRONMENTS` in `scripts/registry.py` and to every environment `enum` in `schemas/record.schema.json`, then add a gateway for it.
- **Many teams.** One repository with `CODEOWNERS` works for a long time. If it grows too large, split records into per-team repositories that this repository pulls in before validation, and keep the compiler and schema central.
- **External servers.** Use the official MCP Registry as a discovery source. Copy what you need into an internal `MCPServer` record with a pinned digest. Approval and grants stay internal.
- **Shared reporting.** Export `owner`, `operation`, and `data_classification` from the snapshot to your CMDB or risk dashboard, so the catalog stays the single source of truth.

## References

- [Official MCP Registry](https://github.com/modelcontextprotocol/registry)
- [GitHub Actions workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)

## License

[MIT](LICENSE)
