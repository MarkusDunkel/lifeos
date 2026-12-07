"""Pytest plugin: run the whole test session with the clock moved to $TRAVEL_TO."""
import os
import time_machine

_t = None

def pytest_configure(config):
    global _t
    _t = time_machine.travel(os.environ["TRAVEL_TO"], tick=True)
    _t.start()

def pytest_unconfigure(config):
    if _t:
        _t.stop()
