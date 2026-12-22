#!/usr/bin/env python3
"""Patch expo-modules-jsi 58.0.24 for Xcode 26.3 / Swift 6.2 sending check.

Wraps the synchronous stack-allocated `slot` pointer in the package's own
`UncheckedSendable` helper inside `withEncodedValue` (JavaScriptObject.swift),
matching the idiom already used in JavaScriptRuntime.swift.
"""
from pathlib import Path
import sys

TARGET = Path(
    "node_modules/expo-modules-jsi/apple/Sources/ExpoModulesJSI/Runtime/Values/JavaScriptObject.swift"
)

OLD = """    nonisolated(unsafe) let slot = buffer.baseAddress!
    expo.emplaceUndefined(slot)
    defer {
      expo.destroyValues(slot, 1)
    }
    // The runtime can't be deallocated during a call on its JavaScript thread, so it's borrowed without
    // a retain.
    try runtime._withUnsafeGuaranteedRef { runtime in
      try JavaScriptActor.assumeIsolated {
        try encode(JavaScriptValue.Slot(slot), runtime)
      }
    }"""

NEW = """    let slot = buffer.baseAddress!
    let sendableSlot = UncheckedSendable(slot)
    expo.emplaceUndefined(slot)
    defer {
      expo.destroyValues(slot, 1)
    }
    // The runtime can't be deallocated during a call on its JavaScript thread, so it's borrowed without
    // a retain.
    try runtime._withUnsafeGuaranteedRef { runtime in
      try JavaScriptActor.assumeIsolated {
        try encode(JavaScriptValue.Slot(sendableSlot.value), runtime)
      }
    }"""


def main() -> int:
    if not TARGET.is_file():
        print(f"ERROR: Target file not found: {TARGET}", file=sys.stderr)
        return 1
    src = TARGET.read_text()
    if NEW in src:
        print(f"Already patched: {TARGET}")
        return 0
    if OLD not in src:
        print(f"ERROR: Expected snippet not found in {TARGET}", file=sys.stderr)
        return 1
    TARGET.write_text(src.replace(OLD, NEW, 1))
    print(f"Patched {TARGET} with UncheckedSendable(slot).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
