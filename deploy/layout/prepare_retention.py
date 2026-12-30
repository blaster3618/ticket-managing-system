"""Stage a post-success hook for the grouped hosted Linux switch controller."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat

END = """  note('Restored previous deployment')
  raise
if __name__=='__main__':
 with (STATE/'start-web.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  run()"""
SNAPSHOT = """ before=json.loads((ADMIN/'layout.json').read_text())['commits']['previous']"""
SUCCESS = """  need(P(verified('current'))==target and P(verified('previous'))==source,'Link refresh failed')
  note('Verified switch to '+dst)
 except BaseException:"""

HOOK = """
 if args[0]=='update' and target!=previous:
  try:
   import runpy
   def verify_pair():
    need(P(verified('current'))==target and P(verified('previous'))==source,'Check kept releases')
   helper=OPS/'retention.py'
   need(helper.resolve(strict=True)==helper and helper.is_file() and helper.stat().st_nlink==1,'Check helper')
   need(sha(helper)==@HASH@,'Review cleanup tool')
   need(previous.name==before[:7] and source.name==former_current[:7],'Review old releases')
   runpy.run_path(str(helper))['hosted'](BASE,ADMIN,before,former_current,desired,verify_pair)
   note('Retired displaced rollback '+previous.name)
  except Exception as exc:
   note('Update verified. Review release cleanup ('+type(exc).__name__+').')
"""


def prepare(source, digest):
    # Keep retirement out of the recovery handler, while still inside run() and its existing lock.
    anchors = ("\ndef run():\n", "\n if args[0]=='preflight':", SNAPSHOT, SUCCESS, END)
    if not re.fullmatch('[a-f0-9]{64}', digest) or 'retention.py' in source:
        raise ValueError('Review cleanup helper or existing hook')
    if any(source.count(item) != 1 for item in anchors) or not source.rstrip().endswith(END):
        raise ValueError('Review private switch controller before installing')
    positions = [source.index(item) for item in anchors]
    if positions != sorted(positions):
        raise ValueError('Unexpected switch order')
    source = source.replace(
        SNAPSHOT,
        SNAPSHOT + '\n' + SNAPSHOT.replace('before=', 'former_current=').replace("['previous']", "['current']"),
    )
    index = source.rindex("if __name__=='__main__':")
    result = source[:index] + HOOK.replace('@HASH@', repr(digest)) + source[index:]
    compile(result, 'switch.py', 'exec')
    return result


def stage(root, output):
    parent = root / 'staging'
    controller = root / 'ops/switch.py'
    helper = Path(__file__).resolve().with_name('retention.py')
    if os.name != 'posix' or output.parent != parent or parent.stat().st_mode & 0o077:
        raise ValueError('Use private Linux staging')
    for path in (controller, helper):
        info = path.lstat()
        if path.resolve(strict=True) != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Expected trusted canonical files')
    data = helper.read_bytes()
    compile(data, helper.name, 'exec')
    result = prepare(controller.read_text('utf-8'), hashlib.sha256(data).hexdigest())
    output.mkdir(mode=0o700)
    for name, content in [('switch.py', result.encode()), ('retention.py', data)]:
        with (output / name).open('xb') as stream:
            stream.write(content)
        (output / name).chmod(0o600)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--stage', type=Path, required=True)
    options = parser.parse_args()
    stage(options.root, options.stage)
