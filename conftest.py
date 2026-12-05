"""Test-session defaults."""
import os

# Production switches some setups off (core/strategy_switches.py).  The suite still tests their logic, so every setup is on
# unless a test sets STRATEGIES_OFF itself.
os.environ.setdefault("STRATEGIES_OFF", "none")
