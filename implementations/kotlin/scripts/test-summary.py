#!/usr/bin/env python3
"""Summarize JUnit XML results under build/test-results (all test tasks)."""
import glob, sys
import xml.etree.ElementTree as ET
tot = {'tests': 0, 'failures': 0, 'errors': 0, 'skipped': 0}
for p in sorted(glob.glob('build/test-results/*/*.xml')):
    r = ET.parse(p).getroot()
    for k in tot: tot[k] += int(r.get(k))
    flag = '' if r.get('failures') == '0' and r.get('errors') == '0' else '  <-- FAIL'
    if '-v' in sys.argv or flag: print(f"{r.get('name')}: {r.get('tests')} tests, {r.get('time')}s{flag}")
print('TOTAL', tot)
