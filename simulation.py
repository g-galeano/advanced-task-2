import csv
import gc
import statistics
import sys
import time
from pathlib import Path


DATASET = Path(__file__).with_name("upload") / "medcorp_legacy_dump.csv"
ITERATIONS = 25
PATIENT_READ_COUNT = 1_000


def load_rows(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def build_bcnf(rows):
    """Build dictionaries equivalent to the normalized relations."""
    patients = {}
    doctors = {}
    wards = {}
    treatments = {}
    appointments = {}
    blood_types = {}
    specialties = {}

    for appointment_id, row in enumerate(rows, start=1):
        patient_id = row["Patient_ID"]
        doctor_id = row["Doctor_ID"]
        ward_id = row["Ward_ID"]
        treatment_code = row["Treatment_Code"]
        blood_type = row["Patient_Blood_Type"]
        specialty = row["Doctor_Specialty"]

        patients.setdefault(
            patient_id,
            {
                "Patient_ID": patient_id,
                "Patient_Name": row["Patient_Name"],
                "Patient_DOB": row["Patient_DOB"],
                "Blood_Type": blood_type,
            },
        )
        doctors.setdefault(
            doctor_id,
            {
                "Doctor_ID": doctor_id,
                "Doctor_Name": row["Doctor_Name"],
                "Doctor_Phone": row["Doctor_Phone"],
                "Specialty_Name": specialty,
            },
        )
        wards.setdefault(
            ward_id,
            {"Ward_ID": ward_id, 
             "Ward_Location": row["Ward_Location"]},
        )
        treatments.setdefault(
            treatment_code,
            {
                "Treatment_Code": treatment_code,
                "Treatment_Description": row["Treatment_Description"],
                "Treatment_Cost": row["Treatment_Cost"],
            },
        )
        blood_types.setdefault(blood_type, {"Blood_Type": blood_type})
        specialties.setdefault(specialty, {"Specialty_Name": specialty})
        appointments[appointment_id] = {
            "Appointment_ID": appointment_id,
            "Appointment_Date": row["Appointment_Date"],
            "Patient_ID": patient_id,
            "Doctor_ID": doctor_id,
            "Ward_ID": ward_id,
            "Treatment_Code": treatment_code,
        }

    return {
        "patients": patients,
        "doctors": doctors,
        "wards": wards,
        "treatments": treatments,
        "blood_types": blood_types,
        "specialties": specialties,
        "appointments": appointments,
    }


def deep_size(value, seen=None):
    if seen is None:
        seen = set()
    object_id = id(value)
    if object_id in seen:
        return 0
    seen.add(object_id)
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        size += sum(deep_size(k, seen) + deep_size(v, seen) for k, v in value.items())
    elif isinstance(value, (list, tuple, set, frozenset)):
        size += sum(deep_size(item, seen) for item in value)
    return size


def measure(operation, iterations=ITERATIONS):
    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        operation()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples)


def make_flat_mutation(rows, doctor_id, new_phone):
    def operation():
        for row in rows:
            if row["Doctor_ID"] == doctor_id:
                row["Doctor_Phone"] = new_phone

    return operation


def make_normalized_mutation(bcnf, doctor_id, new_phone):
    def operation():
        bcnf["doctors"][doctor_id]["Doctor_Phone"] = new_phone

    return operation


def reconstruct_flat(rows, patient_ids):
    patient_set = set(patient_ids)
    return [row for row in rows if row["Patient_ID"] in patient_set]


def reconstruct_normalized(bcnf, patient_ids):
    appointments_by_patient = {}
    for appointment in bcnf["appointments"].values():
        appointments_by_patient.setdefault(appointment["Patient_ID"], []).append(appointment)

    records = []
    for patient_id in patient_ids:
        patient = bcnf["patients"][patient_id]
        for appointment in appointments_by_patient.get(patient_id, []):
            doctor = bcnf["doctors"][appointment["Doctor_ID"]]
            ward = bcnf["wards"][appointment["Ward_ID"]]
            treatment = bcnf["treatments"][appointment["Treatment_Code"]]
            records.append(
                {
                    "Patient_ID": patient_id,
                    "Patient_Name": patient["Patient_Name"],
                    "Patient_DOB": patient["Patient_DOB"],
                    "Patient_Blood_Type": patient["Blood_Type"],
                    "Appointment_Date": appointment["Appointment_Date"],
                    "Doctor_ID": doctor["Doctor_ID"],
                    "Doctor_Name": doctor["Doctor_Name"],
                    "Doctor_Specialty": doctor["Specialty_Name"],
                    "Doctor_Phone": doctor["Doctor_Phone"],
                    "Ward_ID": ward["Ward_ID"],
                    "Ward_Location": ward["Ward_Location"],
                    "Treatment_Code": treatment["Treatment_Code"],
                    "Treatment_Description": treatment["Treatment_Description"],
                    "Treatment_Cost": treatment["Treatment_Cost"],
                }
            )
    return records


def main():
    if not DATASET.exists():
        raise FileNotFoundError(f"Dataset not found: {DATASET}")

    rows = load_rows(DATASET)
    bcnf = build_bcnf(rows)
    patient_ids = list(bcnf["patients"])[:PATIENT_READ_COUNT]
    doctor_id = rows[0]["Doctor_ID"]
    original_phone = bcnf["doctors"][doctor_id]["Doctor_Phone"]

    flat_mutation = make_flat_mutation(rows, doctor_id, "BENCHMARK-PHONE")
    normalized_mutation = make_normalized_mutation(bcnf, doctor_id, "BENCHMARK-PHONE")
    flat_mutation_ms = measure(flat_mutation)
    for row in rows:
        if row["Doctor_ID"] == doctor_id:
            row["Doctor_Phone"] = original_phone
    normalized_mutation_ms = measure(normalized_mutation)
    bcnf["doctors"][doctor_id]["Doctor_Phone"] = original_phone

    flat_read_ms = measure(lambda: reconstruct_flat(rows, patient_ids))
    normalized_read_ms = measure(lambda: reconstruct_normalized(bcnf, patient_ids))

    gc.collect()
    flat_bytes = deep_size(rows)
    gc.collect()
    normalized_bytes = deep_size(bcnf)

    print(f"Rows: {len(rows):,}")
    print(f"Patients reconstructed: {len(patient_ids):,}")
    print(f"Flat memory (MB): {flat_bytes / 1024 / 1024:.3f}")
    print(f"BCNF memory (MB): {normalized_bytes / 1024 / 1024:.3f}")
    print(f"Flat mutation median (ms): {flat_mutation_ms:.6f}")
    print(f"BCNF mutation median (ms): {normalized_mutation_ms:.6f}")
    print(f"Flat read median (ms): {flat_read_ms:.6f}")
    print(f"BCNF read median (ms): {normalized_read_ms:.6f}")
    print(f"Flat records reconstructed: {len(reconstruct_flat(rows, patient_ids)):,}")
    print(f"BCNF records reconstructed: {len(reconstruct_normalized(bcnf, patient_ids)):,}")


if __name__ == "__main__":
    main()
