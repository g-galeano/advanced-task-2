import statistics
import threading
import time


THREAD_COUNTS = (2, 4, 8, 16, 32)
SYNTHETIC_DELAY_SECONDS = 0.001
RUNS = 5


class DoctorRecord:
    def __init__(self):
        self.phone_update_count = 0


class AppointmentRecord:
    def __init__(self):
        self.version = 0


def phase_one_race(thread_count):
    doctor = DoctorRecord()
    start_barrier = threading.Barrier(thread_count)

    def transaction():
        start_barrier.wait()
        value = doctor.phone_update_count  # READ
        time.sleep(SYNTHETIC_DELAY_SECONDS)  # network/database delay
        doctor.phone_update_count = value + 1  # WRITE

    threads = [threading.Thread(target=transaction) for _ in range(thread_count)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed_ms = (time.perf_counter() - start) * 1000
    return thread_count, thread_count, doctor.phone_update_count, elapsed_ms


def phase_two_strict_lock(thread_count):
    doctor = DoctorRecord()
    lock = threading.Lock()
    start_barrier = threading.Barrier(thread_count)

    def transaction():
        start_barrier.wait()
        with lock:
            value = doctor.phone_update_count  # READ
            time.sleep(SYNTHETIC_DELAY_SECONDS)  # delay while lock is held
            doctor.phone_update_count = value + 1  # WRITE

    threads = [threading.Thread(target=transaction) for _ in range(thread_count)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed_ms = (time.perf_counter() - start) * 1000
    return thread_count, thread_count, doctor.phone_update_count, elapsed_ms


def phase_two_deadlock_probe(timeout_seconds=0.05):
    doctor_lock = threading.Lock()
    appointment_lock = threading.Lock()
    barrier = threading.Barrier(2)
    completed = []

    def first_transaction():
        with doctor_lock:
            barrier.wait()
            time.sleep(SYNTHETIC_DELAY_SECONDS)
            acquired = appointment_lock.acquire(timeout=timeout_seconds)
            if acquired:
                appointment_lock.release()
            completed.append(acquired)

    def second_transaction():
        with appointment_lock:
            barrier.wait()
            time.sleep(SYNTHETIC_DELAY_SECONDS)
            acquired = doctor_lock.acquire(timeout=timeout_seconds)
            if acquired:
                doctor_lock.release()
            completed.append(acquired)

    first = threading.Thread(target=first_transaction)
    second = threading.Thread(target=second_transaction)
    first.start()
    second.start()
    first.join(timeout_seconds * 4)
    second.join(timeout_seconds * 4)
    deadlock_detected = first.is_alive() or second.is_alive() or not all(completed)
    return deadlock_detected


def median_run(function, thread_count):
    samples = [function(thread_count) for _ in range(RUNS)]
    return {
        "threads": thread_count,
        "expected": samples[-1][1],
        "actual_median": statistics.median(item[2] for item in samples),
        "time_ms_median": statistics.median(item[3] for item in samples),
        "lost_updates": statistics.median(item[1] - item[2] for item in samples),
    }


def main():
    print("PHASE 1: UNENFORCED ACCESS / LOST UPDATE RACE")
    print("threads expected actual lost_updates time_ms")
    for count in THREAD_COUNTS:
        result = median_run(phase_one_race, count)
        print(
            result["threads"],
            result["expected"],
            int(result["actual_median"]),
            int(result["lost_updates"]),
            f'{result["time_ms_median"]:.3f}',
        )

    print("\nPHASE 2: STRICT ISOLATION / BOTTLENECK")
    print("threads expected actual lost_updates time_ms")
    for count in THREAD_COUNTS:
        result = median_run(phase_two_strict_lock, count)
        print(
            result["threads"],
            result["expected"],
            int(result["actual_median"]),
            int(result["lost_updates"]),
            f'{result["time_ms_median"]:.3f}',
        )

    print("\nPHASE 2 DEADLOCK PROBE")
    print("opposite lock ordering detected:", phase_two_deadlock_probe())


if __name__ == "__main__":
    main()
