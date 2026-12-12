#!/usr/bin/env python3
"""Prepare/install/remove only this selector's recurring Notchpeak entry.

Python 3.6+; no selector imports, credentials read, or survey API requests.
Run with Notchpeak SLURM_CONF, or on a Notchpeak login node.
"""
import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import tempfile

BEGIN = '# BEGIN trig_tde_sara_daily'
END = '# END trig_tde_sara_daily'


def merge_schedule(existing, block):
    """Preserve unrelated entries and replace one explicitly managed block."""
    if existing.count(BEGIN) != existing.count(END) or existing.count(BEGIN) > 1:
        raise ValueError('Malformed managed schedule markers; nothing was installed.')
    if BEGIN in existing:
        first, after_first = existing.split(BEGIN, 1)
        _, last = after_first.split(END, 1)
        return first + block.rstrip('\n') + last
    for line in existing.splitlines():
        if line.strip() and not line.lstrip().startswith('#') and 'trig_tde_sara' in line:
            raise ValueError('An unmarked TDE schedule already exists; review it before adding another.')
    return existing + ('\n' if existing and not existing.endswith('\n') else '') + block


def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--install', action='store_true', help='Install the prepared entry; activates recurrence')
    action.add_argument('--remove', action='store_true', help='Remove only this managed entry')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    block = (root / 'slurm_daily.scrontab').read_text()
    if not args.install and not args.remove:
        print(block, end='')
        print('\nPREVIEW ONLY: no schedule has been installed.')
        print('Run on a Notchpeak login node after verifying its controller uses Utah local time.')
        return 0
    cfg = run('scontrol', 'show', 'config')
    if cfg.returncode:
        raise ValueError('Could not read Slurm configuration: ' + cfg.stderr.strip())
    fields = dict(re.findall(r'^\s*(\w+)\s*=\s*(.*?)\s*$', cfg.stdout, re.M))
    if fields.get('ClusterName') != 'notchpeak':
        raise ValueError('Select Notchpeak with SLURM_CONF=/uufs/notchpeak.peaks/sys/var/slurm/etc/slurm.conf, then run this command again.')
    if 'enable' not in re.split(r'[,\s]+', fields.get('ScronParameters', '')):
        raise ValueError('Recurring Slurm jobs are not enabled on Notchpeak (ScronParameters). No schedule was changed.')
    previous = run('scrontab', '-l')
    if previous.returncode:
        message = (previous.stdout + previous.stderr).lower()
        if not re.search(r'no\s+(?:s?crontab|slurm crontab)\b', message):
            raise ValueError('Could not read existing Slurm schedule: ' + previous.stderr.strip())
        existing = ''
    else:
        existing = previous.stdout
    if args.remove:
        if BEGIN not in existing:
            print('No managed daily TDE entry was found; nothing changed.')
            return 0
        candidate = merge_schedule(existing, '')
    else:
        candidate = merge_schedule(existing, block)
    if candidate == existing:
        print('The requested schedule is already installed; no duplicate was created.')
        return 0
    backup_dir = Path.home() / 'TDE_private' / 'schedules'
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', prefix='scrontab_before_tde_' + datetime.now().strftime('%Y%m%dT%H%M%S') + '_',
                                     suffix='.txt', dir=str(backup_dir), delete=False) as saved:
        saved.write(existing)
        backup = saved.name
    with tempfile.NamedTemporaryFile(mode='w', prefix='tde_scrontab_', suffix='.txt', delete=False) as proposed:
        proposed.write(candidate)
        proposed_path = proposed.name
    try:
        applied = run('scrontab', proposed_path)
        if applied.returncode:
            raise ValueError('Slurm did not accept the schedule: ' + applied.stderr.strip())
    finally:
        os.unlink(proposed_path)
    print('Previous schedule saved privately at: ' + backup)
    print('Daily TDE entry removed; other entries preserved.' if args.remove else 'Daily TDE entry installed; other entries preserved.')
    if not args.remove:
        print('Verify its eligibility time in Utah local time:')
        print("TZ=America/Denver squeue -M notchpeak -u u6080952 --name=trig_tde_sara_daily -O JobID:18,EligibleTime:24,StartTime:24,ReasonList:36")
        print('EligibleTime should show 11:00; the predicted StartTime can be later because of queueing.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
