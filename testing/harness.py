"""Tiny pass/fail harness — no pytest dependency, readable output.

Each check reports a one-line verdict with the evidence that produced it,
so a passing run is still worth reading.
"""

import traceback


class Suite:
    def __init__(self, title):
        self.title = title
        self.passed = 0
        self.failed = []
        print(f'\n{title}\n{"=" * len(title)}')

    def _log(self, ok, name, detail):
        print(f'  [{"PASS" if ok else "FAIL"}] {name}' +
              (f' — {detail}' if detail else ''))
        if ok:
            self.passed += 1
        else:
            self.failed.append(f'{name}: {detail}')

    def check(self, name, fn):
        """fn() -> (ok, detail) or a bare truthy value."""
        try:
            result = fn()
        except Exception as e:                    # includes StegoError/SystemExit
            self._log(False, name, f'raised {type(e).__name__}: {e}')
            if not isinstance(e, SystemExit):
                traceback.print_exc()
            return False
        ok, detail = result if isinstance(result, tuple) else (bool(result), '')
        self._log(bool(ok), name, detail)
        return bool(ok)

    def rejects(self, name, fn, expect):
        """fn() must raise, and the message must contain `expect`."""
        try:
            fn()
        except BaseException as e:
            msg = str(e)
            ok = expect.lower() in msg.lower()
            self._log(ok, name, f'"{msg[:96]}"' if ok else
                      f'wrong message: "{msg[:96]}" (wanted "{expect}")')
            return ok
        self._log(False, name, 'no error raised — it was accepted')
        return False

    def section(self, title):
        print(f'\n  -- {title} --')

    def done(self):
        total = self.passed + len(self.failed)
        print(f'\n{self.title}: {self.passed}/{total} passed')
        for f in self.failed:
            print(f'  FAILED  {f}')
        return 0 if not self.failed else 1
