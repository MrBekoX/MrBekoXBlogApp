"""Check that local image builds use pinned inputs and exclude private files."""

from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DockerBuildTests(unittest.TestCase):
    def test_git_ignores_private_build_contexts(self):
        for path in ("private/publication-probe.env", "feature-prompts/source.md", "docker/.env"):
            with self.subTest(path=path):
                result = subprocess.run(["git", "check-ignore", "--quiet", path], cwd=ROOT)
                self.assertEqual(result.returncode, 0)

    def test_base_images_are_immutable_and_private_contexts_cannot_be_reincluded(self):
        for component in ("backend", "frontend", "ai-agent-service"):
            dockerfile = ROOT / "docker" / component / "Dockerfile"
            with self.subTest(component=component):
                for line in dockerfile.read_text().splitlines():
                    if line.startswith("FROM "):
                        self.assertRegex(line.split()[1], r"@sha256:[0-9a-f]{64}$")
                patterns = {
                    line.strip()
                    for line in dockerfile.with_name("Dockerfile.dockerignore").read_text().splitlines()
                    if line.strip() and not line.lstrip().startswith("#")
                }
                self.assertTrue({"**/private", "**/feature-prompts", "**/author-profile.local",
                                 "**/.agent_checkpoints", "**/*.env", "**/.env.*", "**/out"}.issubset(patterns))
                self.assertFalse(any(pattern.startswith("!") for pattern in patterns))

    def test_apng_codec_build_uses_pinned_source_and_no_network_protocols(self):
        media = ROOT / "docker/backend/build-apng-ffmpeg.sh"
        self.assertTrue(media.is_file(), "APNG codec build must be reproducible")
        script = media.read_text()
        for required in ("sha256sum", "--disable-network", "--disable-autodetect",
                         "--disable-everything", "--enable-demuxer=apng",
                         "--enable-protocol=file,pipe"):
            self.assertIn(required, script)
        dockerfile = (ROOT / "docker/backend/Dockerfile").read_text()
        self.assertIn("/usr/share/doc/blogapp-ffmpeg/build-apng-ffmpeg.sh", dockerfile)
        self.assertIn("BLOGAPP_FFMPEG_PATH=/usr/local/bin/ffmpeg", dockerfile)


if __name__ == "__main__":
    unittest.main()
