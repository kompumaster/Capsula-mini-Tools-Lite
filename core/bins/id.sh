#!/bin/sh
# Мини-замена id для стокового /etc/profile: в BusyBox нет апплета id.
case "$1" in
  -u) echo 0 ;;
  -g) echo 0 ;;
  -un) echo root ;;
  -gn) echo root ;;
  *) echo "uid=0(root) gid=0(root) groups=0(root)" ;;
esac
