"""Tests run in 8 processes, so each one gets a single maths thread. Set before numpy is imported."""
import os

for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(name, "1")
