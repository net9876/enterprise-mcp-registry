import copy
import unittest

from scripts.registry import ROOT, RegistryError, compile_snapshot, load_registry, validate_links


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.contracts = load_registry(ROOT)

    def test_production_routes_only_approved_tools(self):
        snapshot = compile_snapshot(self.records, self.contracts, "prod")
        routes = snapshot["gateways"]["prod-internal"]["routes"]
        self.assertEqual(set(routes), {"incidents-mcp.get_incident_summary"})
        self.assertEqual(set(snapshot["approved_workloads"]), {"incidents-mcp"})
        self.assertEqual(set(snapshot["agents"]), {"support-agent"})
        self.assertEqual(snapshot["direct_servers"], {})
        self.assertEqual(snapshot["default_policy"], "deny")

    def test_development_has_direct_route_and_approval_requirement(self):
        snapshot = compile_snapshot(self.records, self.contracts, "dev")
        policies = snapshot["gateways"]["dev-internal"]["policies"]
        self.assertTrue(policies[0]["requires_approval"])
        direct = snapshot["direct_servers"]["telemetry-mcp"]
        self.assertIn("get_service_health", direct["routes"])
        self.assertEqual(direct["policies"][0]["agent"], "operations-agent")

    def test_write_grant_requires_approval(self):
        records = copy.deepcopy(self.records)
        records["Grant"]["operations-incident-note"]["requires_approval"] = False
        with self.assertRaisesRegex(RegistryError, "write tools require"):
            validate_links(records)

    def test_grant_cannot_route_through_other_environment(self):
        records = copy.deepcopy(self.records)
        records["Grant"]["support-incident-summary"]["via"] = "dev-internal"
        with self.assertRaisesRegex(RegistryError, "gateway is outside"):
            validate_links(records)

    def test_direct_route_requires_explicit_opt_in(self):
        records = copy.deepcopy(self.records)
        records["MCPServer"]["telemetry-mcp"]["deployments"]["dev"]["allow_direct"] = False
        with self.assertRaisesRegex(RegistryError, "direct access is disabled"):
            validate_links(records)

    def test_grant_cannot_target_pending_deployment(self):
        records = copy.deepcopy(self.records)
        records["MCPServer"]["incidents-mcp"]["deployments"]["prod"]["approval"] = "pending"
        with self.assertRaisesRegex(RegistryError, "deployment is not approved"):
            validate_links(records)

    def test_unknown_tool_reference_is_rejected(self):
        records = copy.deepcopy(self.records)
        records["Grant"]["support-incident-summary"]["tool"] = "unknown-tool"
        with self.assertRaisesRegex(RegistryError, "unknown Tool"):
            validate_links(records)

    def test_snapshot_is_stable_and_changes_when_policy_changes(self):
        baseline = compile_snapshot(self.records, self.contracts, "prod")
        self.assertEqual(baseline, compile_snapshot(self.records, self.contracts, "prod"))
        records = copy.deepcopy(self.records)
        records["Grant"]["support-incident-summary"]["rate_limit"]["requests_per_minute"] = 10
        updated = compile_snapshot(records, self.contracts, "prod")
        self.assertNotEqual(baseline["snapshot_id"], updated["snapshot_id"])


if __name__ == "__main__":
    unittest.main()
