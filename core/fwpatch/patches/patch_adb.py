"""ADB: `adbd` (USB functionfs + TCP :5555) в системном разделе.

Стоковый `S89usbgadget.sh` создаёт configfs-гаджет, монтирует
functionfs в `/dev/usb-ffs/adb` и запускает `/usr/bin/adbd` перед
привязкой UDC. Наш `adbd` слушает одновременно USB и TCP :5555
(`ADB_TCP_PORT` переопределяет порт, 0 отключает TCP), без проверки
ключа.
"""

from __future__ import annotations

from fwpatch.tar_tree import TarTree

from .common import (Ask, asset_sha, drop_asset, present_sha,
                     put_asset)

KEY = "adb"
TITLE = "ADB(USB+5555)"
SUMMARY = "ADB: USB и порт 5555, без ключа"
PART = "system"
KIND = "toggle"
FLAG = "adb"
ORDER = 11

FILES = (
    ("usr/bin/adbd", "adbd", 0o755),
)

# Имена файлов в status.txt.
LOGICAL = {
    "usr/bin/adbd": "adbd",
}

# Старый вариант до USB: adbd-tcp + S91adbd.sh. При перепатче удаляем
# только наши файлы (по SHA-256), чтобы не оставить второй демон.
LEGACY = {
    "usr/bin/adbd-tcp": (
        "2afe9c0aace08550592fb5c2f5622f29f4bf0507fe5d08e33ed8c3d57db1ad23"),
    "etc/init.d/S91adbd.sh": (
        "4201c82b7ace3a17b26b96f44e9629e037c80456407907fcbd0c76bdfec6d83d"),
}


def _drop_legacy(tree: TarTree) -> None:
    for path, digest in LEGACY.items():
        if tree.kind(path) == "file" and tree.sha256(path) == digest:
            tree.remove(path)


def apply(tree: TarTree, ask: Ask | None = None) -> None:
    for path, asset, mode in FILES:
        put_asset(tree, path, asset, mode, ask)
    _drop_legacy(tree)


def remove(tree: TarTree, ask: Ask | None = None) -> None:
    for path, asset, _mode in FILES:
        drop_asset(tree, path, asset, ask)
    _drop_legacy(tree)


def detect(tree: TarTree) -> tuple[str, dict[str, str]]:
    """ADB включён, если на месте наш `adbd` с совпадающим хешем."""
    hashes = {}
    for path, _asset, _mode in FILES:
        digest = present_sha(tree, path)
        if digest is not None:
            hashes[LOGICAL[path]] = digest
    state = "on"
    for path, asset, _mode in FILES:
        if tree.kind(path) != "file" or tree.sha256(path) != asset_sha(asset):
            state = "off"
            break
    return state, hashes
