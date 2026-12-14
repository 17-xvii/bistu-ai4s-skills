#!/usr/bin/env bash
# [ILLUSTRATIVE EXAMPLE ONLY] Launch script overriding config batch_size
set -euo pipefail
python train.py --config config.yaml --batch_size 128 --lr 3e-4 --epochs 50
