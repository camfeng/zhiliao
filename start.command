#!/bin/zsh
cd -- "${0:A:h}"
export PYTHONUTF8=1
python3 -X utf8 server.py
read -k 1 '?按任意键关闭'
