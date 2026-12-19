"""Bell-number bounded set partition generation and bitmask helpers."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from functools import lru_cache

DEFAULT_MAX_INTERACTING_OBJECTS: int = 7  # Bell number B_7 = 877 (Appendix B.1)


def bell_number(n: int) -> int:
    """Compute the n-th Bell number B_n."""
    if n < 0:
        raise ValueError(f"n must be non-negative, got {n}")
    if n == 0:
        return 1
    row = [1]
    for i in range(1, n + 1):
        new_row = [row[-1]]
        for j in range(i):
            new_row.append(new_row[-1] + row[j])
        row = new_row
    return row[0]


def generate_set_partitions(items: Sequence[int]) -> Iterator[list[list[int]]]:
    """Yield all set partitions of ``items``, starting with the single intact block."""
    seq = list(items)
    n = len(seq)
    if n == 0:
        yield []
        return
    if n == 1:
        yield [[seq[0]]]
        return

    blocks: list[list[int]] = []

    def _backtrack(index: int) -> Iterator[list[list[int]]]:
        if index == n:
            yield [list(block) for block in blocks]
            return
        element = seq[index]
        for block in blocks:
            block.append(element)
            yield from _backtrack(index + 1)
            block.pop()
        blocks.append([element])
        yield from _backtrack(index + 1)
        blocks.pop()

    yield from _backtrack(0)


@lru_cache(maxsize=16)
def index_partitions_as_bitmasks(n: int) -> tuple[tuple[int, ...], ...]:
    """Return every set partition of ``0..n-1`` encoded as tuples of bitmasks.

    Cached per size ``n`` so repeated evaluations up to ``n = 7`` (877 partitions)
    do zero partition generation work at runtime.
    """
    if n < 0:
        raise ValueError(f"n must be non-negative, got {n}")
    if n == 0:
        return ()

    results: list[tuple[int, ...]] = []
    for part in generate_set_partitions(list(range(n))):
        masks = tuple(sum(1 << idx for idx in block) for block in part)
        results.append(masks)
    return tuple(results)
