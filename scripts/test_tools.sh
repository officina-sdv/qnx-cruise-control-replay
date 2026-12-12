#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run the tests of the tools. Needs only Python 3.10. Status 0 when every set passes.
. "$(dirname "$0")/lib.sh"
bad=0
for d in adapter comparator view interfaces/public/tools tools; do
  if out=$(python3 -B -m unittest discover -s "$d" 2>&1); then printf '  %sOK%s    %-26s %s\n' "$G" "$N" "$d" "$(echo "$out" | grep -E '^Ran [0-9]+ tests')"
  else printf '  %sFAIL%s  %s\n' "$R" "$N" "$d"; echo "$out" | tail -15; bad=1; fi
done
exit $bad
