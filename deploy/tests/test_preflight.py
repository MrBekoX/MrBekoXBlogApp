"""Configuration acceptance gates; no containers, credentials or providers used."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("deploy_preflight", Path(__file__).parents[1] / "preflight.py")
module = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(module)

API_IMAGE = "registry/blog:api-1234567@sha256:" + "a" * 64
AGENT_IMAGE = "registry/blog:agent-1234567@sha256:" + "b" * 64
WEB_IMAGE = "registry/blog:web-1234567@sha256:" + "c" * 64


def release_manifest() -> dict:
    return {
        "schema_version": 1,
        "revision": "d" * 40,
        "release_tag": "1234567",
        "images": {"api": API_IMAGE, "agent": AGENT_IMAGE, "web": WEB_IMAGE},
    }


def release_config() -> dict:
    config = {"services": {
        "postgres": {"environment": {"POSTGRES_USER": "blogapp", "POSTGRES_DB": "blogdb",
                                        "POSTGRES_PASSWORD": "p" * 48}},
        "redis": {"environment": {"REDISCLI_AUTH": "r" * 48}},
        "rabbitmq": {},
        "rabbitmq-definitions": {"image": AGENT_IMAGE, "environment": {"RABBITMQ_BACKEND_PASSWORD": "b" * 48,
                                                      "RABBITMQ_AGENT_PASSWORD": "a" * 48,
                                                      "RABBITMQ_DECLARER_PASSWORD": "d" * 48}},
        "agent-migrate": {"image": AGENT_IMAGE},
        "api": {"image": API_IMAGE, "environment": {
            "JwtSettings__Secret": "j" * 64, "AdminUser__Password": "admin-real-secret-123",
            "AdminUser__Email": "admin@blog.test", "AgentService__InternalApiKey": "i" * 48}},
        "ai-agent": {"image": AGENT_IMAGE, "environment": {
            "AGENT_LLM_API_KEY": "sk-local-validation-key", "AGENT_LLM_MODEL": "selected-model",
            "AGENT_LLM_BASE_URL": "https://api.openai.com/v1", "AGENT_EMBEDDING_API_KEY": "",
            "AGENT_EMBEDDING_MODEL": "text-embedding-3-small", "AGENT_EMBEDDING_DIMENSIONS": "1536",
            "AGENT_CONTENT_BASE_URL": "http://api:8080/api/v1", "AGENT_CONTENT_SERVICE_KEY": "i" * 48,
            "AGENT_TOPOLOGY_DECLARE": "false"}},
        "frontend": {"image": WEB_IMAGE},
        "nginx": {"environment": {"DOMAIN": "blog.test"},
                  "networks": {"proxy-api": {"ipv4_address": "172.30.250.2"}, "proxy-web": {}},
                  "volumes": [{"type": "volume", "source": "edge", "target": "/etc/nginx/trusted", "read_only": True}]},
        "edge-config": {"network_mode": "none", "environment": {"ALB_TRUSTED_CIDRS": "10.0.1.0/24"},
                        "volumes": [{"type": "volume", "source": "edge", "target": "/edge-config"}]},
    }}
    config["networks"] = {"proxy-api": {"internal": True, "ipam": {"config": [{"subnet": "172.30.250.0/29"}]}}}
    config["services"]["api"]["networks"] = {"default": {}, "proxy-api": {"ipv4_address": "172.30.250.3"}}
    config["services"]["api"]["environment"].update({
        "ForwardedHeaders__Enabled": "true", "ForwardedHeaders__KnownProxies__0": "172.30.250.2"})
    for service, target in (("api", "/app/content/author-profile"),
                            ("ai-agent", "/srv/content/author-profile")):
        config["services"][service]["volumes"] = [{
            "type": "bind", "source": "/opt/blogapp-private/author-profile", "target": target,
            "read_only": True, "bind": {"create_host_path": False}}]
    return config


class PreflightTests(unittest.TestCase):
    def test_complete_release_passes(self):
        self.assertEqual([], module.validate_config(release_config()))

    def test_release_manifest_must_match_each_configured_component(self):
        config = release_config()
        manifest = release_manifest()
        self.assertEqual([], module.validate_release_manifest(config, manifest))
        config["services"]["frontend"]["image"] = WEB_IMAGE.replace("c" * 64, "e" * 64)
        errors = module.validate_release_manifest(config, manifest)
        self.assertTrue(any("frontend" in error for error in errors))
        self.assertNotIn("e" * 64, " ".join(errors))

    def test_manifest_requires_release_identity_and_exact_component_set(self):
        config = release_config()
        for change in ({"schema_version": 2}, {"revision": "unreviewed"}, {"revision": 10**39},
                       {"release_tag": "wrong-release"},
                       {"images": {"api": API_IMAGE, "web": WEB_IMAGE}}, {"images": []}):
            with self.subTest(fields=tuple(change)):
                self.assertTrue(module.validate_release_manifest(config, {**release_manifest(), **change}))

    def test_production_images_reject_tag_only_and_mixed_release_sources(self):
        for bad_image in (API_IMAGE.split("@", 1)[0], API_IMAGE[:-1],
                          API_IMAGE.replace("api-1234567", "api-7654321"),
                          API_IMAGE.replace("registry/blog", "different-registry/blog")):
            with self.subTest(image=bad_image):
                config = release_config()
                config["services"]["api"]["image"] = bad_image
                self.assertTrue(module.validate_config(config))

    def test_missing_and_placeholder_credentials_fail_without_echoing_secret(self):
        for invalid in ("", "CHANGE_ME_" + "private" * 20, "your-production-password"):
            config = release_config()
            config["services"]["api"]["environment"]["JwtSettings__Secret"] = invalid
            errors = module.validate_config(config)
            self.assertTrue(errors)
            if invalid:
                self.assertNotIn(invalid, " ".join(errors))

    def test_external_llm_requires_separate_openai_key(self):
        config = release_config()
        env = config["services"]["ai-agent"]["environment"]
        env["AGENT_LLM_BASE_URL"] = "https://another-provider.test/v1"
        self.assertTrue(module.validate_config(config))
        env["AGENT_EMBEDDING_API_KEY"] = "sk-openai-key-for-validation"
        self.assertEqual([], module.validate_config(config))

    def test_external_embedding_endpoint_requires_an_explicit_embedding_key(self):
        config = release_config()
        env = config["services"]["ai-agent"]["environment"]
        env["AGENT_EMBEDDING_BASE_URL"] = "https://embeddings.example/v1"
        errors = module.validate_config(config)
        self.assertTrue(any("AGENT_EMBEDDING_API_KEY" in error for error in errors))
        self.assertNotIn(env["AGENT_LLM_API_KEY"], " ".join(errors))
        env["AGENT_EMBEDDING_API_KEY"] = "separate-embedding-test-secret"
        self.assertEqual([], module.validate_config(config))

    def test_blank_model_defaults_only_at_the_official_openai_endpoint(self):
        config = release_config()
        env = config["services"]["ai-agent"]["environment"]
        env["AGENT_LLM_MODEL"] = ""
        self.assertEqual([], module.validate_config(config))
        env["AGENT_LLM_BASE_URL"] = "https://another-provider.test/v1"
        env["AGENT_EMBEDDING_API_KEY"] = "sk-openai-key-for-validation"
        self.assertTrue(any("AGENT_LLM_MODEL" in error for error in module.validate_config(config)))

    def test_invalid_model_transport_settings_fail_without_echoing_values(self):
        for field in (
            "AGENT_LLM_API_MODE", "AGENT_LLM_REASONING_EFFORT", "AGENT_LLM_OUTPUT_TOKEN_PARAMETER",
            "AGENT_LLM_SUPPORTS_TEMPERATURE", "AGENT_LLM_STREAM_USAGE",
        ):
            with self.subTest(field=field):
                config = release_config()
                env = config["services"]["ai-agent"]["environment"]
                env["AGENT_LLM_API_MODE"] = "responses"
                env[field] = "private-invalid-setting"
                errors = " ".join(module.validate_config(config))
                self.assertIn(field, errors)
                self.assertNotIn("private-invalid-setting", errors)

    def test_valid_worker_transport_options_pass_preflight(self):
        config = release_config()
        env = config["services"]["ai-agent"]["environment"]
        env.update(AGENT_LLM_API_MODE="responses", AGENT_LLM_REASONING_EFFORT="none",
                   AGENT_LLM_OUTPUT_TOKEN_PARAMETER="max_tokens", AGENT_LLM_SUPPORTS_TEMPERATURE=" false ",
                   AGENT_LLM_STREAM_USAGE="yes")
        self.assertEqual([], module.validate_config(config))

    def test_native_search_requires_an_unambiguous_official_credentials_boundary(self):
        for change, invalid in (
            ({"AGENT_WEB_SEARCH_PROVIDER": "openai", "AGENT_MAX_WEB_SEARCH_CALLS": "2"}, None),
            ({"AGENT_WEB_SEARCH_PROVIDER": "unsupported"}, "AGENT_WEB_SEARCH_PROVIDER"),
            ({"AGENT_WEB_SEARCH_PROVIDER": "openai", "AGENT_LLM_BASE_URL": "https://private-llm.test/v1"},
             "AGENT_LLM_BASE_URL"),
            ({"AGENT_WEB_SEARCH_PROVIDER": "openai", "AGENT_WEB_SEARCH_URL": "https://private-search.test/v1"},
             "AGENT_WEB_SEARCH_URL"),
            ({"AGENT_WEB_SEARCH_PROVIDER": "openai", "AGENT_WEB_SEARCH_API_KEY": "fixture-secret"},
             "AGENT_WEB_SEARCH_API_KEY"),
            ({"AGENT_MAX_WEB_SEARCH_CALLS": "-1"}, "AGENT_MAX_WEB_SEARCH_CALLS"),
        ):
            with self.subTest(settings=tuple(change), invalid=invalid):
                config = release_config()
                config["services"]["ai-agent"]["environment"].update(change)
                errors = module.validate_config(config)
                if invalid:
                    self.assertIn(invalid, " ".join(errors))
                    self.assertNotIn("fixture-secret", " ".join(errors))
                else:
                    self.assertEqual([], errors)

    def test_release_and_migration_drift_fail(self):
        for service in ("api", "frontend", "ai-agent", "agent-migrate", "rabbitmq-definitions"):
            config = release_config()
            config["services"][service]["image"] += "-different-release"
            self.assertTrue(module.validate_config(config), service)

    def test_auth_model_topology_and_domain_errors_are_rejected(self):
        for key, value in (("AGENT_CONTENT_SERVICE_KEY", "different"),
                           ("AGENT_EMBEDDING_MODEL", "hashing"),
                           ("AGENT_EMBEDDING_DIMENSIONS", "8"),
                           ("AGENT_TOPOLOGY_DECLARE", "true")):
            config = release_config()
            config["services"]["ai-agent"]["environment"][key] = value
            self.assertTrue(module.validate_config(config), key)
        config = release_config()
        config["services"]["nginx"]["environment"]["DOMAIN"] = 'blog.test; include /etc/secrets;'
        self.assertTrue(module.validate_config(config))

    def test_broker_credentials_must_be_distinct(self):
        config = release_config()
        credentials = config["services"]["rabbitmq-definitions"]["environment"]
        credentials["RABBITMQ_AGENT_PASSWORD"] = credentials["RABBITMQ_BACKEND_PASSWORD"]
        self.assertTrue(module.validate_config(config))

    def test_backend_can_check_exact_wire_v2_queues_without_consuming_them(self):
        spec = importlib.util.spec_from_file_location("rabbitmq_definitions", Path(__file__).parents[1] / "rabbitmq-definitions.py")
        definitions_module = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(definitions_module)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "definitions.json"
            with patch.object(definitions_module, "password_hash", return_value="fixture-hash"), \
                 patch.object(definitions_module, "Path", return_value=output):
                definitions_module.main()
            definitions = json.loads(output.read_text(encoding="utf-8"))

        backend = next(rule for rule in definitions["permissions"] if rule["user"] == "backend_svc")
        self.assertEqual("", backend["configure"])
        for queue in ("agent.execute.v2.q", "agent.control.v2.q"):
            self.assertRegex(queue, backend["write"])
            self.assertNotRegex(queue, backend["read"])
        for unrelated in ("amq.default", "agent.execute.q", "agent.execute.v2.q.dlq", "agent.content.q"):
            self.assertNotRegex(unrelated, backend["write"])
        self.assertRegex("blog.agent.commands", backend["write"])
        self.assertRegex("backend.agent.events.q", backend["read"])

    def test_profile_bundle_mounts_are_required_readonly_existing_and_identical(self):
        for mutation in (
            lambda mount: mount.update(source="relative/private/profile"),
            lambda mount: mount.update(source="/opt/different-profile"),
            lambda mount: mount.update(read_only=False),
            lambda mount: mount.update(type="volume"),
            lambda mount: mount["bind"].update(create_host_path=True),
            # Older exporters can omit false; newer exporters can omit true.
            # An ambiguous projection must not authorize directory creation.
            lambda mount: mount.update(bind={}),
            lambda mount: mount.pop("bind"),
            lambda mount: mount.update(bind=None),
            lambda mount: mount["bind"].update(create_host_path=None),
        ):
            config = release_config()
            mutation(config["services"]["ai-agent"]["volumes"][0])
            self.assertTrue(module.validate_config(config))
        config = release_config()
        config["services"]["api"].pop("volumes")
        self.assertTrue(module.validate_config(config))

    def test_host_profile_gate_rejects_tracked_example_without_echoing_identity(self):
        sample = Path(__file__).resolve().parents[2] / "src/content/author-profile"
        errors = module.validate_private_profile(str(sample))
        self.assertTrue(errors)
        self.assertNotIn("Sample Author", " ".join(errors))

    def test_host_profile_gate_rejects_absent_bundle(self):
        self.assertTrue(module.validate_private_profile(""))


if __name__ == "__main__":
    unittest.main()
