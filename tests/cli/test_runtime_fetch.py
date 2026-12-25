"""x86sim runtime fetch when 7-Zip doesn't unpack everything: the fetch fails and keeps the download. Offline: curl, ipsw and
7z are stand-ins, first in PATH, and X86SIM_ROOT is a temporary folder. The stand-in 7z says what 7-Zip 26.04 says, and ends
as it does. Needs tools/launcher built (cargo build --release), or X86SIM_BIN."""
import base64, json, os, plistlib, shutil, subprocess, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BIN = Path(os.environ.get("X86SIM_BIN", REPO / "tools/launcher/target/release/x86sim"))
ROOT = "Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"
CACHES = ROOT + "/System/Library/Caches/com.apple.dyld"
AAR = "the download"

CURL = """#!/bin/bash
case "${@: -1}" in
*.dvtdownloadableindex) cat "$FAKE/index" ;;
*/v2/assets) cat "$FAKE/jwt" ;;
*) while [ $# -gt 1 ]; do [ "$1" != -o ] || printf '%s' "$AAR" > "$2"; shift; done; echo download >> "$FAKE/downloads" ;;
esac
"""
IPSW = """#!/bin/bash
[ "$1 $2" = "fw aea" ] || exit 1
echo image > "${@: -1}/1.dmg"
"""
# FAKE/7z.stops: a command that ends it after the first files
SEVENZIP = """#!/bin/bash
if [ "$1" = l ]; then
	printf 'Path = %s\\nSymbolic Link = \\n\\nPath = %s\\nSymbolic Link = link\\n' "$RR/first" "$RR/link2"
	exit 0
fi
for a; do case $a in -o*) out=${a#-o} ;; esac; done
mkdir -p "$out/$CACHES"
echo first > "$out/$RR/first"
echo cache > "$out/$CACHES/dyld_sim_shared_cache_arm64"
echo "ERROR: Dangerous link via another link was ignored : $RR/link2 : link" >&2
[ ! -e "$FAKE/7z.stops" ] || . "$FAKE/7z.stops"
echo last > "$out/$RR/last"
exit 2
"""


@unittest.skipUnless(BIN.is_file(), f"{BIN} is not built")
class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="runtime-fetch-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "bin").mkdir()
        (self.tmp / "root").mkdir()
        (self.tmp / "root/cli").symlink_to(REPO / "cli")
        for name, text in {"curl": CURL, "ipsw": IPSW, "7z": SEVENZIP}.items():
            (self.tmp / "bin" / name).write_text(text)
            (self.tmp / "bin" / name).chmod(0o755)
        (self.tmp / "index").write_bytes(plistlib.dumps({"downloadables": [{
            "platform": "com.apple.platform.iphoneos", "name": "iOS 27.0", "fileSize": len(AAR), "architectures": ["arm64"],
            "simulatorVersion": {"version": "27.0", "buildUpdate": "24A1"}}]}))
        asset = {"Build": "24A1", "__BaseURL": "https://example.invalid/", "__RelativePath": "a.aar", "_DownloadSize": len(AAR), "ArchiveDecryptionKey": "k"}
        (self.tmp / "jwt").write_text("." + base64.urlsafe_b64encode(json.dumps({"Assets": [asset]}).encode()).decode().rstrip("=") + ".")
        self.runtime = self.tmp / "root/runtimes/ios-27.0-24A1-arm64"

    def fetch(self):
        env = os.environ | {"PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "X86SIM_ROOT": f"{self.tmp}/root", "X86SIM_SCRATCH": f"{self.tmp}/scratch",
                            "HOME": str(self.tmp), "FAKE": str(self.tmp), "AAR": AAR, "RR": ROOT, "CACHES": CACHES}
        return subprocess.run([BIN, "runtime", "fetch", "24A1"], env=env, capture_output=True, text=True, timeout=60)

    def stops(self, how):
        """a fetch whose 7z ends with the command HOW after the first files, then one whose 7z unpacks everything"""
        (self.tmp / "7z.stops").write_text(how)
        r = self.fetch()
        self.assertNotEqual(r.returncode, 0, "the fetch took half a runtime for a whole one: " + r.stdout + r.stderr)
        self.assertIn("7z did not unpack all of", r.stderr)
        self.assertTrue((self.runtime / "download/runtime.aar").is_file(), "the download is gone")
        self.assertFalse((self.runtime / "RuntimeRoot").exists(), "half a runtime is in place")
        (self.tmp / "7z.stops").unlink()
        self.whole(self.fetch())
        return r

    def whole(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.runtime / "RuntimeRoot/last").read_text(), "last\n")
        self.assertEqual(os.readlink(self.runtime / "RuntimeRoot/link2"), "link")
        self.assertFalse((self.runtime / "download").exists())
        self.assertEqual((self.tmp / "downloads").read_text(), "download\n", "downloaded once")

    def test_links_that_7zip_skips_are_no_failure(self):
        self.whole(self.fetch())

    def test_the_disk_is_full_within_a_file(self):
        r = self.stops("printf '\\n\\nSystem ERROR:\\nerrno=28 : No space left on device\\n' >&2; exit 2")
        self.assertIn("No space left on device", r.stderr)

    def test_no_room_for_another_file(self):
        self.stops('echo "ERROR: Cannot open output file : errno=28 : No space left on device : $out/$RR/last" >&2; exit 2')

    def test_damaged_data(self):
        self.stops('echo "ERROR: CRC Failed : $RR/last" >&2; exit 2')

    def test_a_warning(self):
        self.stops("exit 1")

    def test_it_is_killed(self):
        self.stops("kill -KILL $$")


if __name__ == "__main__":
    unittest.main()
