"""Invalid CLI inputs must exit 2 before the local libusb_init trap is reached."""
import subprocess
import sys

binary = sys.argv[1]
cases = [
    ["dump", "0", "1"], ["dump", "0", "0"],
    ["dump", "0", "0x100000000"],
    ["dump", "0", "0x100000400"],
    ["dump", "0", "18446744073709551615"],
    ["dump", "0", "18446744073709551616"],
    ["dump", "0", "0x10000000000000000"],
    ["dump", "0", "-1"], ["dump", "0", " -1"], ["dump", "0", ""],
    ["dump", "0xfffffc00", "1"], ["dump", "0xfffffc00", "1024"],
    ["dump", "0x100000000", "1024"], ["dump", "0"],
    ["dump", "0", "1024", "2048"],
    ["read", "0xfffffc00"], ["read", "0x100000000"],
    ["read", "18446744073709551616"], ["read", "-1"],
    ["read", ""], ["read", "0", "1024"],
    ["read", "0", "--timeout-ms", "18446744073709551616"],
    ["read", "0", "--timeout-ms", "0"],
    ["read", "0", "--timeout-ms"],
    ["read", "0", "--settle-ms", "2147484"],
    ["read", "0", "--settle-ms", "-1"],
]
for args in cases:
    result = subprocess.run([binary, *args], capture_output=True, text=True, timeout=3)
    if result.returncode != 2:
        raise AssertionError((args, result.returncode, result.stdout, result.stderr))
print(f"PASS: {len(cases)} invalid CLI cases rejected before libusb_init")
