#!/usr/bin/env bash
# Manifest-binding gate shared by the signoff-item9 and signoff-item10 jobs in
# .github/workflows/ci.yml (#142): one harness, parameterized by item. The
# drift step (`klt signoff --attest --check`) cannot see a stale
# signoff/manifest.json, because a re-attested envelope reproduces; this gate
# can. It grades the item under `klt signoff --manifest` against the expected
# outcome for four manifest states: the committed manifest and an unmodified
# scratch copy of it pass, a deleted `content_hash` fails with exactly
# `unanchored_evidence`, and the envelope file's own hash fails with exactly
# `stale_evidence`. Anything it cannot read fails the step instead of
# grading: a klt exit other than 0 (all met) or 3 (unmet overall), or a
# report without exactly one record for the item. Two regression cases keep
# the grader itself honest: a record with no status, and a reason that merely
# contains the expected one, must both be refused. Needs the network (uvx
# fetches the pinned klt), which is why it is not in scripts/check-all.sh.
# Bash, jq, git, sha256sum, uvx. Writes only to its own mktemp directory.
#
# Usage: check-signoff-binding.sh <item-id> <envelope-path> <klt-commit>
#   <item-id>        T1 item number, e.g. 9
#   <envelope-path>  repo path of the item's evidence envelope (case 4 hashes
#                    this file)
#   <klt-commit>     full commit of 2AMLogic/klayout-tools the job pins
# Run from a clean checkout: the last control is `git status --porcelain`.
# Exit: 0 all controls passed, 1 a control failed, 2 usage error.
set -u
usage() { echo "usage: $0 <item-id> <envelope-path> <klt-commit>" >&2; exit 2; }
[ "$#" -eq 3 ] || usage
ID="$1" ENVELOPE="$2" PIN="$3"
case "$ID" in ''|*[!0-9]*) echo "$0: item-id must be a number, got '$ID'" >&2; exit 2 ;; esac
[ -n "$PIN" ] || { echo "$0: klt-commit must not be empty" >&2; exit 2; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)" || exit 1
[ -f "$ROOT/$ENVELOPE" ] || { echo "$0: no envelope at $ENVELOPE" >&2; exit 2; }
cd "$ROOT" || exit 1
KLT=(uvx --from "git+https://github.com/2AMLogic/klayout-tools@$PIN" klt)
T="$(mktemp -d)" || { echo "FAIL cannot allocate the scratch directory" >&2; exit 1; }
trap 'rm -rf "$T"' EXIT
fail=0

# verdict <pass|reason>: grade one item record (stdin). The pass branch needs
# both conjuncts; anything else must be `unmet` with exactly this reason.
verdict() {
  jq -e --arg want "$1" '
    if .status == "met" and .citation.artifact_binding.input_verified == true
    then $want == "pass"
    else $want != "pass" and .status == "unmet" and .reason == $want
    end' >/dev/null
}

expect() { # expect <pass|unmet reason> <label> <manifest-path>
  local want="$1" label="$2" mf="$3" out item rc=0
  # klt exits 3 for an unmet overall signoff. Capture it so the item can still
  # be graded; other nonzero exits are tool errors. stdout only: uvx's
  # "Installed N packages" goes to stderr and is not JSON.
  out=$("${KLT[@]}" signoff --manifest "$mf" --repo-root . --format json) || rc=$?
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then
    echo "FAIL $label: no usable klt report (klt signoff exited $rc)"
    fail=1; return
  fi
  if ! item=$(jq -cse --argjson id "$ID" 'select(length == 1) | .[0].items | arrays
      | map(select(.id == $id)) | select(length == 1) | .[0]' <<<"$out"); then
    echo "FAIL $label: no usable klt report (expected one report with exactly one item $ID)"
    fail=1; return
  fi
  # Issue #65 pin-bump tripwire. `met` and `input_verified` are equivalent for
  # items 9 and 10 under their ci.yml pins (measured for item 10 against
  # dce956c3, 2026-11-15, and for item 9 against 6bd18bbc8637, 2026-11-30):
  # both grade `met` only from a "generic" citation, which grades `met` only
  # once its artifact binding is verified, and an `unmet` item carries no
  # citation at all. So no manifest state separates the two conjuncts, and
  # this asserts the equivalence itself for every state graded below: silent
  # today, red on a pin bump that decouples the predicates.
  if ! jq -e '(.status == "met") == (.citation.artifact_binding.input_verified == true)' \
      <<<"$item" >/dev/null; then
    echo "FAIL $label: item-$ID status and input verification disagree (#65): $item"
    fail=1
  fi
  if verdict "$want" <<<"$item"; then
    echo "ok   $label"
  else
    echo "FAIL $label: expected '$want', got $item"; fail=1
  fi
}

cp signoff/manifest.json "$T/ok.json"
jq --argjson id "$ID" 'del(.evidence[$id|tostring].content_hash)' signoff/manifest.json > "$T/unanchored.json"
jq --argjson id "$ID" --arg h "sha256:$(sha256sum "$ENVELOPE" | cut -d' ' -f1)" \
   '.evidence[$id|tostring].content_hash = $h' signoff/manifest.json > "$T/stale.json"
expect pass "committed manifest anchors item $ID (the gate itself)" signoff/manifest.json
expect pass "scratch copy through the harness passes" "$T/ok.json"
expect unanchored_evidence "deleted content_hash fails: unanchored_evidence" "$T/unanchored.json"
expect stale_evidence "envelope's own hash fails: stale_evidence" "$T/stale.json"

# Regression cases for the grader, no klt involved: the deleted-anchor control
# must not be accepted without a status, and a reason that merely contains the
# expected one must not match the stale-anchor control.
if verdict unanchored_evidence <<< "$(printf '{"id":%s,"reason":"unanchored_evidence"}' "$ID")"; then
  echo "FAIL deleted-anchor control accepted a missing status"; fail=1
fi
if verdict stale_evidence <<< "$(printf '{"id":%s,"status":"unmet","reason":"stale_evidence_fallback"}' "$ID")"; then
  echo "FAIL stale-anchor control accepted a different reason"; fail=1
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "FAIL the step wrote into the checkout:"; git status --porcelain; fail=1
fi
exit $fail
