"""build.sh boot when the phone's container ends before the first frame: the boot fails at once and says why, and its mtlvk
goes, but not the one of another boot. The real scripts run against a stand-in Darling and a stand-in mtlvk, in process
namespaces of their own."""
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
APART = ["unshare", "-rmpf", "--mount-proc"]
MTLVK = """import signal, socket, sys
s = socket.socket(socket.AF_UNIX)
s.bind(sys.argv[-1])
s.listen()
signal.pause()
"""
DARLING = """#!/bin/bash
case $1 in shell)
	[ ! -e "$ISIM_WORK/other" ] || echo "1 /other.sock" > "$ISIM_WORK/run/mtlvk-watch.pid"
	echo "the container's last words"
	exit 7 ;;
esac
"""


@unittest.skipUnless(subprocess.run([*APART, "true"], capture_output=True).returncode == 0, "no namespaces here")
class BootEnds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="isim-boot-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = self.tmp / "work"
        jobs = self.work / "devices/iphone/LaunchDaemons"
        for d in (jobs, self.work / "bin", self.work / "dprefix"):
            d.mkdir(parents=True)
        (jobs.parent / "boot.sh").touch()
        (jobs / "com.x86sim.metalhostd.plist").write_bytes(plistlib.dumps({"EnvironmentVariables": {"X86SIM_MTLVK_SOCKET": str(self.tmp / "m.sock")}}))
        self.scripts = self.tmp / "isim/tools/native"
        self.scripts.mkdir(parents=True)
        for f in HERE.glob("*.sh"):
            shutil.copy(f, self.scripts)
        for f in ("mkdev.py", "panelhz.py"):
            (self.scripts / f).touch()
        (self.tmp / "mtlvk.py").write_text(MTLVK)
        for f, text in {self.work / "bin/darling": DARLING, self.tmp / "mtlvk": f'#!/bin/bash\nexec python3 {self.tmp}/mtlvk.py "$0" "$1"\n'}.items():
            f.write_text(text)
            f.chmod(0o755)

    def boot(self):
        """the boot's exit status and output, and how many mtlvk are left after it. 20 s: it waits 300 s for a frame"""
        ours = ("ISIM_", "DPREFIX", "XDG_RUNTIME_DIR", "DBUS_")
        env = {k: v for k, v in os.environ.items() if not k.startswith(ours)} | {
            "ISIM_ANY_ARCH": "1", "ISIM_WORK": str(self.work), "ISIM_MTLVK_BIN": str(self.tmp / "mtlvk")}
        run = f'timeout 20 bash {self.scripts}/build.sh boot; r=$?; echo "left: $(grep -la "[m]tlvk.py" /proc/[0-9]*/cmdline | wc -l)"; exit $r'
        r = subprocess.run([*APART, "bash", "-c", run], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def test_it_fails_at_once_and_its_mtlvk_goes(self):
        rc, said = self.boot()
        self.assertEqual(rc, 1, said)
        self.assertIn("the phone ended before its first frame", said)
        self.assertIn("the container's last words\nrc=7\n", said)
        self.assertIn("left: 0", said)
        self.assertFalse((self.work / "run/mtlvk.pid").exists())

    def test_the_mtlvk_of_another_boot_stays(self):
        (self.work / "other").touch()
        rc, said = self.boot()
        self.assertEqual(rc, 1, said)
        self.assertIn("left: 1", said)
        self.assertEqual((self.work / "run/mtlvk-watch.pid").read_text(), "1 /other.sock\n")


if __name__ == "__main__":
    unittest.main()
