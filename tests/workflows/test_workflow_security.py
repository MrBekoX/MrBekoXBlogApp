"""Guard public build permissions and private-context boundaries without running CI."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"


def workflow(name: str) -> dict:
    # BaseLoader preserves GitHub's `on` key and boolean input expressions.
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


class WorkflowSecurityTests(unittest.TestCase):
    def test_actions_are_immutable_and_checkout_does_not_persist_credentials(self):
        for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
            document = workflow(path.name)
            self.assertEqual(document["permissions"], {"contents": "read"}, path.name)
            self.assertNotIn("pull_request_target", document["on"], path.name)
            for job in document["jobs"].values():
                self.assertNotIn("uses", job, "Reusable workflows require explicit security review")
                permissions = job.get("permissions", document["permissions"])
                self.assertNotIn("write", permissions.values())
                runs = "\n".join(step.get("run", "") for step in job.get("steps", []))
                self.assertNotRegex(runs, r"\bdocker\s+(?:image\s+)?(?:login|push)\b|"
                                          r"\bdocker\s+(?:buildx\s+)?build\b[^\n]*--push\b|"
                                          r"(?m:^\s*(?:ssh|scp)\s)|(?:\./|bash\s+)deploy\.sh")
                for step in job.get("steps", []):
                    if "uses" not in step:
                        continue
                    self.assertRegex(step["uses"], r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
                    self.assertFalse(step["uses"].startswith(("docker/login-action@", "aws-actions/")))
                    if step["uses"].startswith("actions/checkout@"):
                        self.assertEqual(step.get("with", {}).get("persist-credentials"), "false")

    def test_image_workflow_is_manual_and_build_only(self):
        validation = workflow("image-build.yml")
        self.assertEqual(set(validation["on"]), {"workflow_dispatch"})
        inputs = validation["on"]["workflow_dispatch"]["inputs"]
        self.assertNotIn("push_images", inputs)
        self.assertFalse(any(re.search(r"profile|biography|bundle|password|secret|token|credential", name)
                             for name in inputs))
        self.assertEqual(set(validation["jobs"]), {"build"})
        build = validation["jobs"]["build"]
        self.assertEqual(build.get("permissions", validation["permissions"]), {"contents": "read"})
        self.assertNotIn("outputs", build)
        self.assertFalse(any(step.get("uses", "").startswith(("actions/upload-artifact@",
                                                            "actions/download-artifact@"))
                             for step in build["steps"]))
        source = (WORKFLOWS / "image-build.yml").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"ghcr\.io|secrets\.|github\.token|GITHUB_OUTPUT|"
                                    r"docker\s+image\s+load\b|release-manifest\.json|checksums\.sha256")

    def test_public_image_inputs_are_validated_before_build(self):
        steps = workflow("image-build.yml")["jobs"]["build"]["steps"]
        validation_index, validator = next((index, step) for index, step in enumerate(steps)
                                           if step.get("name") == "Validate public release inputs")
        build_index = next(index for index, step in enumerate(steps) if "docker build " in step.get("run", ""))
        self.assertLess(validation_index, build_index)
        self.assertNotIn("if", validator)
        self.assertNotEqual(validator.get("continue-on-error"), "true")
        approved = {"RELEASE_TAG": "fixture-v1", "PUBLIC_SITE_URL": "https://blog.example.org",
                    "PUBLIC_AUTHOR_NAME": "Fixture Byline"}
        cases = (({}, True), ({"RELEASE_TAG": "latest"}, False),
                 ({"PUBLIC_SITE_URL": "https://blog.example.org/posts"}, False),
                 ({"PUBLIC_AUTHOR_NAME": "Sample Author"}, False),
                 ({"PUBLIC_TWITTER_HANDLE": "@invalid-name"}, False))
        for overrides, accepted in cases:
            with self.subTest(overrides=overrides):
                result = subprocess.run(["bash", "-e", "-c", validator["run"]],
                                        env=approved | overrides, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_new_local_images_are_required_to_pass_immutable_scans(self):
        build = workflow("image-build.yml")["jobs"]["build"]
        steps = build["steps"]
        self.assertRegex(build["env"]["LOCAL_IMAGE_NAME"], r"^[a-z][a-z0-9-]+$")
        build_index, builder = next((index, step) for index, step in enumerate(steps)
                                    if "docker build " in step.get("run", ""))
        export_index, exporter = next((index, step) for index, step in enumerate(steps)
                                      if "docker image save " in step.get("run", ""))
        self.assertLess(build_index, export_index)
        self.assertIn('image="$LOCAL_IMAGE_NAME:$component-$RELEASE_TAG"', exporter["run"])
        self.assertIn('docker image save --output "$RUNNER_TEMP/release-images/$component.tar" "$image"',
                      exporter["run"])
        for component in ("api", "agent", "web"):
            self.assertIn(f'-t "$LOCAL_IMAGE_NAME:{component}-$RELEASE_TAG"', builder["run"])
        scans = [(index, step) for index, step in enumerate(steps)
                 if step.get("uses", "").startswith("aquasecurity/trivy-action@")]
        self.assertEqual(len(scans), 3)
        self.assertEqual({step["with"]["input"] for _, step in scans},
                         {"${{ runner.temp }}/release-images/" + component + ".tar"
                          for component in ("api", "agent", "web")})
        for index, step in scans:
            self.assertLess(export_index, index)
            self.assertNotIn("if", step)
            self.assertNotEqual(step.get("continue-on-error"), "true")
            self.assertNotIn("image-ref", step["with"])
            self.assertEqual(step["with"]["scan-type"], "image")
            self.assertEqual(step["with"]["exit-code"], "1")
            self.assertEqual(step["with"]["ignore-unfixed"], "false")
            self.assertEqual(set(step["with"]["severity"].split(",")), {"HIGH", "CRITICAL"})
            self.assertRegex(step["with"]["version"], r"^v\d+\.\d+\.\d+$")
            self.assertTrue({"vuln", "secret"}.issubset(step["with"]["scanners"].split(",")))

    def test_public_workflows_do_not_require_the_private_deployment_tree(self):
        for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
            with self.subTest(workflow=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?<![\w.-])deploy[/\\]")

    def test_legacy_workflow_is_absent_and_private_contexts_are_ignored(self):
        self.assertFalse((WORKFLOWS / "ci-cd.yml").exists())
        for path in ("private/publication-probe.env", "feature-prompts/source.md", "docker/.env",
                     ".github/workflows/local.env"):
            result = subprocess.run(["git", "check-ignore", "--quiet", path], cwd=ROOT)
            self.assertEqual(result.returncode, 0, path)
        result = subprocess.run(["git", "check-ignore", "--quiet", ".github/workflows/publication-probe.yml"], cwd=ROOT)
        self.assertEqual(result.returncode, 1, "Public workflows must use normal Git tracking")

    def test_base_images_are_immutable_and_private_contexts_cannot_be_reincluded(self):
        for component in ("backend", "frontend", "ai-agent-service"):
            dockerfile = ROOT / "docker" / component / "Dockerfile"
            for line in dockerfile.read_text().splitlines():
                if line.startswith("FROM "):
                    self.assertRegex(line.split()[1], r"@sha256:[0-9a-f]{64}$")
            patterns = {line.strip() for line in dockerfile.with_name("Dockerfile.dockerignore").read_text().splitlines()
                        if line.strip() and not line.lstrip().startswith("#")}
            self.assertTrue({"**/private", "**/feature-prompts", "**/author-profile.local",
                             "**/.agent_checkpoints", "**/*.env", "**/.env.*", "**/out"}.issubset(patterns))
            self.assertFalse(any(pattern.startswith("!") for pattern in patterns))
        for job in workflow("ai-agent-ci.yml")["jobs"].values():
            for service in job.get("services", {}).values():
                self.assertRegex(service["image"], r"@sha256:[0-9a-f]{64}$")

    def test_apng_codec_build_uses_pinned_source_and_no_network_protocols(self):
        media = ROOT / "docker/backend/build-apng-ffmpeg.sh"
        self.assertTrue(media.is_file(), "APNG codec build must be reproducible")
        script = media.read_text(encoding="utf-8")
        for required in ("sha256sum", "--disable-network", "--disable-autodetect",
                         "--disable-everything", "--enable-demuxer=apng",
                         "--enable-protocol=file,pipe"):
            self.assertIn(required, script)
        dockerfile = (ROOT / "docker/backend/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("/usr/share/doc/blogapp-ffmpeg/build-apng-ffmpeg.sh", dockerfile)
        self.assertIn("BLOGAPP_FFMPEG_PATH=/usr/local/bin/ffmpeg", dockerfile)


if __name__ == "__main__":
    unittest.main()
