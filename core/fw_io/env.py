# SPDX-License-Identifier: MIT
"""Чтение u-boot окружения и определение активного слота.

Слот берётся из u-boot env (`boot_part`), который недоступен через
`store`: окружение выгружается текстом в DRAM (`env export -t`) и
читается обратно через `upload mem`. Активный слот сверяется с
`active_slot` из того же env.
"""

from __future__ import annotations

ENV_ADDR = 0x0200_0000   # DRAM-скретч под текст окружения
ENV_SIZE = 0x1_0000      # 64 КиБ (текст; сам раздел env больше)


def capture_env(transport) -> str:
    """Текст u-boot окружения: `mw.b` → `env export -t` → `read_mem`."""
    transport.command(f"mw.b {ENV_ADDR:#x} 0 {ENV_SIZE:#x}")
    transport.command(f"env export -t {ENV_ADDR:#x}")
    raw = transport.read_mem(ENV_ADDR, ENV_SIZE)
    text = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
    return text.rstrip("\x55").strip()


def _value(text: str, key: str) -> str | None:
    for line in text.splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return None


_BOOT_PART_SLOT = {"boot_a": "system_a", "boot_b": "system_b"}
_ACTIVE_SLOT_SLOT = {
    "_a": "system_a", "_b": "system_b",
    "a": "system_a", "b": "system_b",
}


def parse_slot(env_text: str) -> str:
    """Активный слот: `system_a` / `system_b` / `unknown`.

    Основной источник - `boot_part` (`boot_a`/`boot_b`); сверяется с
    `active_slot` (`_a`/`_b`). Расхождение или отсутствие - `unknown`.
    """
    boot_part = _value(env_text, "boot_part")
    active_slot = _value(env_text, "active_slot")
    from_boot = _BOOT_PART_SLOT.get(boot_part) if boot_part else None
    from_active = _ACTIVE_SLOT_SLOT.get(active_slot) if active_slot else None
    if from_boot and from_active and from_boot != from_active:
        return "unknown"
    return from_boot or from_active or "unknown"


__all__ = ["ENV_ADDR", "ENV_SIZE", "capture_env", "parse_slot"]
