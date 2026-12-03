#!/usr/bin/env python3
"""Compile the real argument parser without libusb; recount retained capture data."""
import csv
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / 'analysis/ffs_s1m2_20261011'


def check_cli():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        harness = directory / 'cli.c'
        harness.write_text('#define FFS_PROBE_CLI_ONLY\n#include "' +
                           (DATA / 'ffs_probe.c').as_posix() + '"\n' + r'''
int main(int argc, char **argv) {
    struct probe_args args;
    int result = parse_args(argc, argv, &args);
    if (result == 0)
        printf("%d %d %u %u\n", args.timeout_ms, args.mode,
               args.fine_start, args.fine_end);
    return result;
}
''')
        binary = directory / 'cli'
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        str(harness), '-o', str(binary)], check=True)
        # parse_args statuses: 0 valid, 1 help, 2 invalid. No libusb code is built.
        cases = [
            ([], 0, '500 0 0 0'),
            (['25'], 0, '25 0 0 0'),
            (['500', 'points'], 0, '500 0 0 0'),
            (['500', 'full'], 0, '500 1 0 0'),
            (['500', 'fine', '1000', '10ff'], 0, '500 2 4096 4351'),
            (['1', 'fine', '0x0000', 'ffff'], 0, '1 2 0 65535'),
            (['2147483647', 'fine', 'ffff', 'ffff'], 0,
             '2147483647 2 65535 65535'),
            (['--help'], 1, ''), (['-h'], 1, ''),
            (['--fine'], 2, ''), (['0', 'full'], 2, ''),
            (['-1', 'full'], 2, ''), (['2147483648'], 2, ''),
            (['500junk'], 2, ''), (['500', 'typo'], 2, ''),
            (['500', 'fine'], 2, ''),
            (['500', 'fine', '1000'], 2, ''),
            (['500', 'fine', '1000', '0fff'], 2, ''),
            (['500', 'fine', '0000', '10000'], 2, ''),
            (['500', 'fine', '-1', 'ffff'], 2, ''),
            (['500', 'fine', '0000', 'ffffjunk'], 2, ''),
            (['500', 'full', 'extra'], 2, ''),
            (['500', 'fine', '0', '1', 'extra'], 2, ''),
        ]
        for argv, result, output in cases:
            completed = subprocess.run([str(binary), *argv], capture_output=True,
                                       text=True, check=False)
            assert completed.returncode == result, (argv, completed.returncode)
            assert completed.stdout.strip() == output, (argv, completed.stdout)
        print(f'PASS: {len(cases)} argument-parser cases (compiled without USB)')


def check_data():
    points = re.findall(r'^0x([0-9a-fA-F]{4}) : (.*)$',
                        (DATA / 'ffs_scan.txt').read_text(), re.MULTILINE)
    assert len(points) == 256
    assert len({int(index, 16) for index, _ in points}) == 256
    stable = [(int(index, 16), value) for index, value in points
              if re.fullmatch(r'0x([0-9a-f]{2})  0x\1  stable', value)]
    assert len(stable) == 230
    assert sum(index == 0 for index, _ in stable) == 1
    assert sum(index != 0 for index, _ in stable) == 229
    assert sum('LIBUSB_ERROR_PIPE' in value for _, value in points) == 26
    expected = {
        'fine_obj_tail.csv': (256, 0x0000, 0x00ff),
        'fine_confirm1.csv': (256, 0x1000, 0x10ff),
        'fine_confirm2.csv': (256, 0x5400, 0x54ff),
        'fine_omo.csv': (1537, 0x2e00, 0x3400),
        'fine_pattern78.csv': (5889, 0xe000, 0xf700),
    }
    all_indices = []
    for name, (count, start, end) in expected.items():
        with (DATA / name).open(newline='') as stream:
            rows = list(csv.DictReader(stream))
        indices = [int(row['wIndex'], 16) for row in rows]
        assert len(rows) == count
        assert indices == list(range(start, end + 1))
        for row, index in zip(rows, indices):
            if row['pass1'] != '-' or row['pass2'] != '-':
                assert row['pass1'] == row['pass2'] != '-'
                assert index % 0x100 == 0
        all_indices.extend(indices)
    assert len(all_indices) == len(set(all_indices)) == 8194
    print('PASS: 256 coarse, 230 stable incl. baseline, 229 nonzero; 8194 fine rows')


if __name__ == '__main__':
    check_cli()
    check_data()
    print('No libusb, QEMU, camera or card access; capture provenance is not established.')
