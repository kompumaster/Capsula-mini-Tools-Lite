"""Запуск портала AP из отдельного процесса."""

import sys

sys.path.insert(0, "/home/microp/micro_hal/examples")

import ap_portal  # noqa: E402


def main():
    problem = ap_portal.start_ap()
    print("AP:", problem or "ok")
    sys.stdout.flush()
    try:
        ap_portal.main()
    finally:
        try:
            ap_portal.stop_ap()
        except Exception as exc:
            print("stop_ap:", exc)


if __name__ == "__main__":
    main()
