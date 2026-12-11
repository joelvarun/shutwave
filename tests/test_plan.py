"""Checks for the exact planner on graphs with a known optimum."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shutwave.plan import build, verify


def test_independent_services_collapse_to_one_stage():
    w = {"a": 100, "b": 300, "c": 200}
    p = build(list(w), w, [])
    assert p.serial_ms == 600
    assert p.optimal_ms == 300          # max weight, nothing waits
    assert p.stages == 1
    assert p.optimal_blocked_max == 0
    assert verify(p, [], w) == []


def test_chain_cannot_be_compressed():
    w = {"a": 100, "b": 300, "c": 200}
    edges = [("a", "b"), ("b", "c")]
    p = build(list(w), w, edges)
    assert p.serial_ms == 600
    assert p.optimal_ms == 600          # a total order already
    assert p.stages == 3
    assert p.critical_path == ["a", "b", "c"]
    assert verify(p, edges, w) == []


def test_diamond_takes_the_heavy_branch():
    w = {"top": 10, "left": 70, "right": 25, "bottom": 5}
    edges = [("top", "left"), ("top", "right"),
             ("left", "bottom"), ("right", "bottom")]
    p = build(list(w), w, edges)
    assert p.serial_ms == 110
    assert p.optimal_ms == 85           # 10 + 70 + 5
    assert p.critical_path == ["top", "left", "bottom"]
    assert p.stages == 3
    assert p.optimal_blocked_max == 3   # top blocks everything downstream
    assert verify(p, edges, w) == []


def test_cycle_is_rejected():
    w = {"a": 1, "b": 1}
    try:
        build(list(w), w, [("a", "b"), ("b", "a")])
    except ValueError:
        return
    raise AssertionError("expected a cycle to be rejected")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok  %s" % fn.__name__)
    print("%d checks passed" % len(fns))
