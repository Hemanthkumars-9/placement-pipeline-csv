# class_summary.py
"""
Usage examples (from placement_pipeline folder, with venv activated):
# summary for a single class:
python class_summary.py --class_id CSE-2025-A

# summary for all classes (writes separate CSV for each):
python class_summary.py --all

# prints help:
python class_summary.py -h
"""
import pandas as pd
import argparse
import os

ATTENDANCE_FILE = "attendance_log.csv"
MASTER_UPDATED = "students_master_updated.csv"
OUT_DIR = "class_summaries"

def load_files():
    if not os.path.exists(ATTENDANCE_FILE):
        raise FileNotFoundError(f"{ATTENDANCE_FILE} not found. Run merge_placement.py first.")
    if not os.path.exists(MASTER_UPDATED):
        raise FileNotFoundError(f"{MASTER_UPDATED} not found. Run merge_placement.py first.")
    att = pd.read_csv(ATTENDANCE_FILE, dtype=str).fillna("")
    students = pd.read_csv(MASTER_UPDATED, dtype=str).fillna("")
    return att, students

def compute_for_class(class_id, att, students):
    # restrict to students of this class
    class_students = students[students['class_id'] == class_id]
    total_students = len(class_students)
    if total_students == 0:
        return {"class_id": class_id, "total_students": 0}

    # join attendance with students to get class_id on attendance rows
    merged = att.merge(students[['student_id','class_id']], on='student_id', how='left', indicator=True)
    merged = merged[merged['class_id'] == class_id]

    # placed = distinct students who have result selected AND event_type placement
    placed_rows = merged[(merged['event_type'].str.lower() == 'placement') & (merged['result'].str.lower() == 'selected')]
    placed_count = placed_rows['student_id'].nunique()

    # internships
    intern_rows = merged[(merged['event_type'].str.lower() == 'internship') & (merged['result'].str.lower() == 'selected')]
    intern_count = intern_rows['student_id'].nunique()

    # trainings completed/passed
    training_rows = merged[(merged['event_type'].str.lower() == 'training') & (merged['result'].str.lower().isin(['completed','passed','selected']))]
    trained_count = training_rows['student_id'].nunique()

    # not placed: students without any selected placement
    not_placed_count = total_students - placed_count

    # placed per company (placement events only)
    placed_by_company = (placed_rows.groupby('company_or_organizer')['student_id']
                         .nunique()
                         .reset_index()
                         .rename(columns={'student_id':'placed_count'})
                         .sort_values('placed_count', ascending=False))

    # average LPA among placed
    try:
        placed_lpa = placed_rows[placed_rows['lpa'].astype(str) != ""]
        placed_lpa['lpa_num'] = pd.to_numeric(placed_lpa['lpa'], errors='coerce')
        avg_lpa = placed_lpa['lpa_num'].mean()
        if pd.isna(avg_lpa):
            avg_lpa = ""
        else:
            avg_lpa = round(float(avg_lpa), 2)
    except Exception:
        avg_lpa = ""

    summary = {
        "class_id": class_id,
        "total_students": int(total_students),
        "placed_count": int(placed_count),
        "intern_count": int(intern_count),
        "trained_count": int(trained_count),
        "not_placed_count": int(not_placed_count),
        "average_lpa_of_placed": avg_lpa,
        "placed_by_company_df": placed_by_company
    }
    return summary

def write_outputs(summary):
    os.makedirs(OUT_DIR, exist_ok=True)
    class_id = summary['class_id']
    # write summary CSV
    meta = {
        "class_id": class_id,
        "total_students": summary.get('total_students',0),
        "placed_count": summary.get('placed_count',0),
        "intern_count": summary.get('intern_count',0),
        "trained_count": summary.get('trained_count',0),
        "not_placed_count": summary.get('not_placed_count',0),
        "average_lpa_of_placed": summary.get('average_lpa_of_placed', "")
    }
    meta_df = pd.DataFrame([meta])
    meta_df.to_csv(os.path.join(OUT_DIR, f"{class_id}_summary_meta.csv"), index=False)

    # company breakdown
    cb = summary.get('placed_by_company_df')
    if cb is None or cb.empty:
        pd.DataFrame(columns=['company_or_organizer','placed_count']).to_csv(os.path.join(OUT_DIR, f"{class_id}_placed_by_company.csv"), index=False)
    else:
        cb.to_csv(os.path.join(OUT_DIR, f"{class_id}_placed_by_company.csv"), index=False)

def print_summary(summary):
    if summary.get('total_students',0) == 0:
        print(f"[{summary['class_id']}] No students found in master roster.")
        return
    print("="*60)
    print(f"Class: {summary['class_id']}")
    print(f"Total students: {summary['total_students']}")
    print(f"Placed (distinct students): {summary['placed_count']}")
    print(f"Internships (distinct students): {summary['intern_count']}")
    print(f"Trained: {summary['trained_count']}")
    print(f"Not placed: {summary['not_placed_count']}")
    avg = summary.get('average_lpa_of_placed', "")
    print(f"Average LPA (placed): {avg if avg != '' else 'N/A'}")
    print("Top companies (placed):")
    cb = summary.get('placed_by_company_df')
    if cb is None or cb.empty:
        print("  None")
    else:
        for _, r in cb.head(10).iterrows():
            print(f"  {r['company_or_organizer']}: {int(r['placed_count'])}")
    print("="*60)
    print(f"CSV outputs written to folder: {OUT_DIR}")
    print()

def main():
    parser = argparse.ArgumentParser(description="Class summaries from attendance_log.csv")
    parser.add_argument("--class_id", type=str, help="class id to summarize (e.g. CSE-2025-A)")
    parser.add_argument("--all", action="store_true", help="compute summaries for all classes found in master")
    args = parser.parse_args()

    att, students = load_files()

    if args.all:
        classes = students['class_id'].dropna().unique().tolist()
        for cid in classes:
            summary = compute_for_class(cid, att, students)
            print_summary(summary)
            write_outputs(summary)
    else:
        if not args.class_id:
            parser.error("Either provide --class_id or use --all")
        cid = args.class_id
        summary = compute_for_class(cid, att, students)
        print_summary(summary)
        write_outputs(summary)

if __name__ == "__main__":
    main()
