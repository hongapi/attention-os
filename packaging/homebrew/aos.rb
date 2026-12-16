class Aos < Formula
  desc "Don't babysit AI. Direct it. — Attention-first control layer for AI agents"
  homepage "https://attention-os.ai"
  url "https://github.com/hongapi/attention-os/archive/refs/tags/v0.3.2.tar.gz"
  sha256 "REPLACE_WITH_RELEASE_TARBALL_SHA256"
  license "MIT"

  depends_on "python@3.12"

  def install
    libexec.install "aos", "bin", "examples", "security"
    (bin/"aos").write_env_script libexec/"bin/aos", PYTHONPATH: libexec
  end

  test do
    assert_match "aos 0.3.2", shell_output("#{bin}/aos --version")
  end
end
