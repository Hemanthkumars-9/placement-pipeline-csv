# merge_placement.py
"""
Idempotent merge script.

Usage examples:
  # default behavior (uses incoming_event.csv and students_master.csv)
  python merge_placement.py

  # specify incoming file:
  python merge_placement.py --incoming new_event_file.csv

  # specify incoming and master:
  python merge_placement.py --incoming new_event_file.csv --master students_master_v2.csv
"""
import pandas as pd
from rapidfuzz import process, fuzz
import uuid
import os
import argparse
import hashlib

# defaults (overridable)
DEFAULT_MASTER = "students_master.csv"
DEFAULT_INCOMING = "incoming_event.csv"
OUTPUT_MASTER_UPDATED = "students_master_updated.csv"
OUTPUT_ATTENDANCE = "attendance_log.csv"
OUTPUT_REVIEW = "review_unmatched.csv"
OUTPUT_FP = "attendance_fingerprints.csv"   # stores fingerprint -> attendance_id mapping

# thresholds
FUZZY_THRESHOLD_ACCEPT = 92
FUZZY_THRESHOLD_REVIEW = 80

def parse_args():
    p = argparse.ArgumentParser(description="Idempotent merge incoming event CSV into master + attendance log")
    p.add_argument("--incoming", "-i", type=str, default=DEFAULT_INCOMING, help="Incoming event CSV file (default: incoming_event.csv)")
    p.add_argument("--master", "-m", type=str, default=DEFAULT_MASTER, help="Master roster CSV file (default: students_master.csv)")
    return p.parse_args()

def load_master(master_path):
    if not os.path.exists(master_path):
        raise FileNotFoundError(f"{master_path} not found in current folder.")
    m = pd.read_csv(master_path, dtype=str).fillna("")
    m['email_norm'] = m['email'].str.strip().str.lower()
    m['name_norm'] = m['name'].str.strip().str.lower()
    return m

def load_incoming(incoming_path):
    if not os.path.exists(incoming_path):
        raise FileNotFoundError(f"{incoming_path} not found.")
    inc = pd.read_csv(incoming_path, dtype=str).fillna("")
    return inc

def row_fingerprint(row):
    """
    Create a stable fingerprint string for an incoming row.
    Use fields that uniquely describe the attendance row:
    raw_name, raw_email, company_or_organizer, event_type, event_date, result, lpa
    Normalize whitespace and lowercase.
    """
    pieces = [
        (row.get('name') or "").strip().lower(),
        (row.get('email') or "").strip().lower(),
        (row.get('company_or_organizer') or "").strip().lower(),
        (row.get('event_type') or "").strip().lower(),
        (row.get('event_date') or "").strip().lower(),
        (row.get('result') or "").strip().lower(),
        str(row.get('lpa') or "").strip().lower()
    ]
    s = "||".join(pieces)
    # use sha1 for short, stable digest
    return hashlib.sha1(s.encode("utf-8")).hexdigest()

def load_existing_fingerprints():
    if not os.path.exists(OUTPUT_FP):
        return {}   # fingerprint -> attendance_id
    fp_df = pd.read_csv(OUTPUT_FP, dtype=str).fillna("")
    return dict(zip(fp_df['fingerprint'], fp_df['attendance_id']))

def save_fingerprints_map(fp_map):
    df = pd.DataFrame([{'fingerprint': k, 'attendance_id': v} for k,v in fp_map.items()])
    df.to_csv(OUTPUT_FP, index=False)

def main():
    args = parse_args()
    master_file = args.master
    incoming_file = args.incoming

    print(f"Using master: {master_file}")
    print(f"Using incoming: {incoming_file}")

    master = load_master(master_file)
    incoming = load_incoming(incoming_file)

    master_index_by_email = {e: sid for e, sid in zip(master['email_norm'], master['student_id']) if e}
    master_names = master['name_norm'].tolist()
    master_ids = master['student_id'].tolist()

    # load current fingerprints (to avoid duplicates)
    existing_fp_map = load_existing_fingerprints()  # fingerprint -> attendance_id
    existing_fp_set = set(existing_fp_map.keys())

    attendance_rows = []
    suggestions = []
    added_fp_map = {}   # new fingerprints we add this run

    for _, row in incoming.iterrows():
        raw_name = row.get('name', "") or ""
        raw_email = str(row.get('email', "")).strip().lower() or ""
        incoming_student_id = str(row.get('student_id', "")).strip() or ""
        company = row.get('company_or_organizer', "") or ""
        event_type = row.get('event_type', "") or ""
        event_date = row.get('event_date', "") or ""
        result = row.get('result', "") or ""
        lpa = row.get('lpa', "") or ""
        attendance_status = row.get('attendance_status', "Attended") or ""

        # compute fingerprint
        fp = row_fingerprint(row)

        # skip if fingerprint already exists
        if fp in existing_fp_set:
            print(f"Skipping duplicate row (fingerprint exists): {raw_name} | {raw_email} | {company} | {event_type} | {event_date}")
            continue

        matched = False
        matched_id = ""
        match_score = ""

        # 1) exact student_id
        if incoming_student_id and incoming_student_id in set(master['student_id']):
            matched = True
            matched_id = incoming_student_id

        # 2) exact email
        if not matched and raw_email:
            mid = master_index_by_email.get(raw_email)
            if mid:
                matched = True
                matched_id = mid

        # 3) fuzzy name
        if not matched and raw_name:
            choice = process.extractOne(raw_name.strip().lower(), master_names, scorer=fuzz.token_sort_ratio)
            if choice:
                cand_name, score, idx = choice
                match_score = int(score)
                if score >= FUZZY_THRESHOLD_ACCEPT:
                    matched = True
                    matched_id = master_ids[idx]

        attendance_id = str(uuid.uuid4())
        attendance_rows.append({
            "attendance_id": attendance_id,
            "fingerprint": fp,
            "event_name": (company + " " + event_type).strip(),
            "event_date": event_date,
            "company_or_organizer": company,
            "event_type": event_type,
            "raw_name": raw_name,
            "raw_email": raw_email,
            "student_id": matched_id,
            "attendance_status": attendance_status,
            "result": result,
            "lpa": lpa,
            "matched": matched,
            "match_score": match_score
        })

        # suggestions for unmatched
        if not matched:
            suggestions.append({
                "raw_name": raw_name,
                "raw_email": raw_email,
                "company_or_organizer": company,
                "event_type": event_type,
                "result": result,
                "lpa": lpa,
                "suggested_student_id": "",
                "suggested_match_score": match_score
            })

        # remember fingerprint -> attendance_id for this run
        added_fp_map[fp] = attendance_id

    # if no new rows to append, finish early
    if not attendance_rows:
        print("No new attendance rows to add (all incoming rows already present). Exiting.")
        # still write review_unmatched.csv maybe empty
        pd.DataFrame(suggestions).to_csv(OUTPUT_REVIEW, index=False)
        return

    # build DataFrame for new attendance rows (excluding fingerprint column for attendance_log, keep separate mapping file)
    att_df = pd.DataFrame(attendance_rows).drop(columns=['fingerprint'])

    # append to attendance log
    if os.path.exists(OUTPUT_ATTENDANCE):
        existing = pd.read_csv(OUTPUT_ATTENDANCE, dtype=str).fillna("")
        combined = pd.concat([existing, att_df], ignore_index=True)
        combined.to_csv(OUTPUT_ATTENDANCE, index=False)
    else:
        att_df.to_csv(OUTPUT_ATTENDANCE, index=False)

    # update fingerprint map file: merge existing map with added map and save
    merged_fp_map = existing_fp_map.copy()
    merged_fp_map.update(added_fp_map)
    save_fingerprints_map(merged_fp_map)

    # recompute master summary fields from full attendance
