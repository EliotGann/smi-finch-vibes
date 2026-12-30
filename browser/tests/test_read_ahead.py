"""Stepping through a long scan fetches the next image in the same direction, and nothing else."""

import threading

import server


def stepper():
    ws, fetched, done = server.Workstation(backend=object()), [], threading.Event()

    def read(index):
        fetched.append(index)
        done.set()

    def step(index, n=100):
        done.clear()
        ws.read_ahead(("run", "primary", "pil"), index, n, read)
        done.wait(0.3)
        for thread in threading.enumerate():
            if thread.name == "smi-read-ahead":
                thread.join(1)
    return step, fetched


def test_the_next_image_in_the_direction_of_travel_is_fetched():
    step, fetched = stepper()
    step(10)  # the first look says nothing about where it goes
    step(11)
    step(12)
    step(11)
    assert fetched == [12, 13, 10]


def test_jumps_and_the_ends_fetch_nothing():
    step, fetched = stepper()
    step(10)
    step(40)  # the slider was dragged
    step(98, 100)
    step(99, 100)  # nothing after the last image
    assert fetched == []


def test_a_failing_read_ahead_is_not_an_error():
    ws = server.Workstation(backend=object())

    def broken(index):
        raise ValueError("gone")

    ws.read_ahead(("a", "b", "c"), 1, 50, broken)
    ws.read_ahead(("a", "b", "c"), 2, 50, broken)
    for thread in threading.enumerate():
        if thread.name == "smi-read-ahead":
            thread.join(1)
    assert not ws.reading
