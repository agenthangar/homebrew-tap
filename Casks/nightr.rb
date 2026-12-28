cask "nightr" do
  version "0.1.5"
  sha256 "10ee6328425576571b33e6721d4e0044e7fdd911f328a71f152ac592cb2ad3ff"

  url "https://github.com/agenthangar/nightr/releases/download/v#{version}/Nightr-#{version}-universal.dmg"
  name "Nightr"
  desc "Keep a Mac awake for coding-agent work"
  homepage "https://nightr.ai"
  depends_on macos: ">= :ventura"

  pkg "Nightr.pkg"
end
