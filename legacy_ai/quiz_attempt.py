"""
quiz_attempt.py — Student Quiz Attempt + CSV Export

Student quiz deta hai terminal mein.
Best score save hota hai DB mein.
Teacher CSV export kar sakta hai.

Usage:
    python quiz_attempt.py --day 1          # Student quiz do
    python quiz_attempt.py --export         # Teacher — CSV export karo
    python quiz_attempt.py --export --day 1 # Specific day ka CSV
    python quiz_attempt.py --leaderboard 1  # Day 1 ka leaderboard

Install:
    pip install psycopg2-binary
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import psycopg2


# ══════════════════════════════════════════════════════════════
#  ✏️  CONFIG
# ══════════════════════════════════════════════════════════════
DB_CONFIG = {
    "host":     os.getenv("DATABASE__HOST", "localhost"),
    "port":     int(os.getenv("DATABASE__PORT", "5432")),
    "database": os.getenv("DATABASE__NAME", "ai_project"),
    "user":     os.getenv("DATABASE__USER", "postgres"),
    "password": os.getenv("DATABASE__PASSWORD", "1234"),
}

TOTAL_QUESTIONS = 20
PASSING_MARKS   = 10
EXPORT_DIR      = Path(__file__).parent / "exports"
# ══════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────
# DB
# ──────────────────────────────────────────────
def connect_db():
    try:
        return psycopg2.connect(**DB_CONFIG)
    except psycopg2.OperationalError as e:
        raise ConnectionError(f"\n❌ DB connect fail!\n   {e}")


def get_quiz(conn, day: int) -> dict | None:
    """Quiz fetch karo."""
    cur = conn.cursor()
    cur.execute("SELECT id, day, title FROM quizzes WHERE day = %s", (day,))
    row = cur.fetchone()
    cur.close()
    if not row:
        return None
    return {"id": row[0], "day": row[1], "title": row[2]}


def get_questions(conn, quiz_id: int) -> list[dict]:
    """Quiz ke questions fetch karo."""
    cur = conn.cursor()
    cur.execute("""
        SELECT id, question, option_a, option_b, option_c, option_d, answer, explanation, difficulty
        FROM quiz_questions
        WHERE quiz_id = %s
        ORDER BY id;
    """, (quiz_id,))
    rows = cur.fetchall()
    cur.close()
    return [
        {
            "id":          r[0],
            "question":    r[1],
            "option_a":    r[2],
            "option_b":    r[3],
            "option_c":    r[4],
            "option_d":    r[5],
            "answer":      r[6],
            "explanation": r[7],
            "difficulty":  r[8],
        }
        for r in rows
    ]


def get_best_score(conn, quiz_id: int, name: str, roll: str) -> int | None:
    """Student ka best score nikalo."""
    cur = conn.cursor()
    cur.execute("""
        SELECT MAX(score) FROM quiz_attempts
        WHERE quiz_id = %s AND student_name = %s AND roll_number = %s
    """, (quiz_id, name, roll))
    row = cur.fetchone()
    cur.close()
    return row[0] if row and row[0] is not None else None


def save_attempt(conn, quiz_id: int, name: str, roll: str, score: int, answers: dict):
    """
    Attempt save karo — best score logic:
    Agar naya score better hai toh save karo.
    """
    cur = conn.cursor()

    best = get_best_score(conn, quiz_id, name, roll)

    # Har attempt save karo — best score track ke liye
    cur.execute("""
        INSERT INTO quiz_attempts
            (quiz_id, student_name, roll_number, score, total, passed, answers)
        VALUES
            (%s, %s, %s, %s, %s, %s, %s);
    """, (
        quiz_id,
        name,
        roll,
        score,
        TOTAL_QUESTIONS,
        score >= PASSING_MARKS,
        json.dumps(answers),
    ))

    conn.commit()
    cur.close()

    is_best = best is None or score > best
    return is_best, best


# ──────────────────────────────────────────────
# Display helpers
# ──────────────────────────────────────────────
def clear():
    os.system("cls" if os.name == "nt" else "clear")


def print_question(q: dict, num: int, total: int):
    diff_icon = {"easy": "🟢", "medium": "🟡", "hard": "🔴"}
    icon      = diff_icon.get(q["difficulty"], "⚪")

    print(f"\n{'─'*60}")
    print(f"  Question {num}/{total}  {icon} {q['difficulty'].upper()}")
    print(f"{'─'*60}")
    print()

    # Word wrap question
    words = q["question"].split()
    line  = []
    lines = []
    for w in words:
        if sum(len(x)+1 for x in line) + len(w) > 56:
            lines.append(" ".join(line))
            line = [w]
        else:
            line.append(w)
    if line:
        lines.append(" ".join(line))
    for l in lines:
        print(f"  {l}")

    print()
    print(f"  A) {q['option_a']}")
    print(f"  B) {q['option_b']}")
    print(f"  C) {q['option_c']}")
    print(f"  D) {q['option_d']}")
    print()


def get_answer() -> str:
    """A/B/C/D input lo."""
    while True:
        ans = input("  Your answer (A/B/C/D): ").strip().upper()
        if ans in ("A", "B", "C", "D"):
            return ans
        print("  ⚠️  Sirf A, B, C ya D enter karo!")


def show_result(correct: bool, q: dict):
    if correct:
        print(f"\n  ✅ Sahi hai! ")
    else:
        print(f"\n  ❌ Galat! Sahi answer: {q['answer']}")
    if q.get("explanation"):
        print(f"  💡 {q['explanation']}")
    input("\n  Press ENTER to continue …")


# ──────────────────────────────────────────────
# Quiz Session
# ──────────────────────────────────────────────
def run_quiz(conn, day: int):
    """Student quiz session."""
    clear()

    # Quiz check
    quiz = get_quiz(conn, day)
    if not quiz:
        print(f"\n❌ Day {day} ka quiz nahi mila!")
        print(f"   Pehle run karo: python quiz_generator.py --day {day}")
        return

    questions = get_questions(conn, quiz["id"])
    if not questions:
        print(f"\n❌ Day {day} ke questions nahi mile!")
        return

    # Student info
    print("=" * 60)
    print(f"  🎯 {quiz['title']}")
    print(f"  📝 {len(questions)} Questions  |  Passing: {PASSING_MARKS}/{TOTAL_QUESTIONS}")
    print("=" * 60)
    print()

    name = input("  Apna naam enter karo: ").strip()
    roll = input("  Roll number enter karo: ").strip()

    if not name or not roll:
        print("  ⚠️  Naam aur roll number zaroori hai!")
        return

    # Previous best
    best = get_best_score(conn, quiz["id"], name, roll)
    if best is not None:
        print(f"\n  ℹ️  Tera previous best score: {best}/{TOTAL_QUESTIONS}")

    input(f"\n  Ready ho? Press ENTER to start … ")

    # Quiz loop
    score          = 0
    answers_record = {}
    correct_count  = 0
    wrong_count    = 0

    for i, q in enumerate(questions, 1):
        clear()
        print_question(q, i, len(questions))
        user_ans = get_answer()

        correct = user_ans == q["answer"]
        if correct:
            score += 1
            correct_count += 1
        else:
            wrong_count += 1

        answers_record[str(q["id"])] = {
            "user_answer":    user_ans,
            "correct_answer": q["answer"],
            "correct":        correct,
        }

        show_result(correct, q)

    # Save attempt
    is_best, prev_best = save_attempt(conn, quiz["id"], name, roll, score, answers_record)

    # Final result
    clear()
    passed     = score >= PASSING_MARKS
    percentage = round(score / TOTAL_QUESTIONS * 100)
    bar_len    = percentage // 5
    bar        = "█" * bar_len + "░" * (20 - bar_len)

    print("=" * 60)
    print(f"  🎊 Quiz Complete!")
    print("=" * 60)
    print()
    print(f"  Student : {name}  |  Roll: {roll}")
    print(f"  Day     : {day}")
    print()
    print(f"  Score   : {score}/{TOTAL_QUESTIONS}  ({percentage}%)")
    print(f"  [{bar}]")
    print()
    print(f"  ✅ Correct : {correct_count}")
    print(f"  ❌ Wrong   : {wrong_count}")
    print()

    if passed:
        print(f"  🎉 PASSED! Congratulations {name}!")
    else:
        print(f"  😔 Failed. Passing marks: {PASSING_MARKS}/{TOTAL_QUESTIONS}")
        print(f"  💪 Dobara try karo — tum kar sakte ho!")

    if is_best:
        print(f"\n  🏆 New Best Score! ({prev_best or 0} → {score})")
    else:
        print(f"\n  ℹ️  Best score: {prev_best}/{TOTAL_QUESTIONS} (previous)")

    print()
    print("=" * 60)


# ──────────────────────────────────────────────
# CSV Export (Teacher)
# ──────────────────────────────────────────────
def export_csv(conn, day: int = None):
    """
    Teacher ke liye CSV export.
    Har student ka BEST score export hoga.
    """
    EXPORT_DIR.mkdir(exist_ok=True)

    cur = conn.cursor()

    day_filter = "AND q.day = %s" if day else ""
    params     = (day,) if day else ()

    cur.execute(f"""
        SELECT
            qa.student_name,
            qa.roll_number,
            q.day,
            q.title,
            MAX(qa.score)                    as best_score,
            {TOTAL_QUESTIONS}                as total,
            ROUND(MAX(qa.score) * 100.0 / {TOTAL_QUESTIONS}, 1) as percentage,
            CASE WHEN MAX(qa.score) >= {PASSING_MARKS} THEN 'Pass' ELSE 'Fail' END as result,
            COUNT(qa.id)                     as attempts,
            MIN(qa.attempted_at)             as first_attempt,
            MAX(qa.attempted_at)             as last_attempt
        FROM quiz_attempts qa
        JOIN quizzes q ON q.id = qa.quiz_id
        WHERE 1=1 {day_filter}
        GROUP BY qa.student_name, qa.roll_number, q.day, q.title
        ORDER BY q.day, best_score DESC, qa.student_name;
    """, params)

    rows = cur.fetchall()
    cur.close()

    if not rows:
        print("  ⚠️  Koi attempts nahi mile!")
        return

    # CSV file naam
    timestamp  = datetime.now().strftime("%Y%m%d_%H%M%S")
    day_suffix = f"_day{day}" if day else "_all"
    filename   = EXPORT_DIR / f"quiz_results{day_suffix}_{timestamp}.csv"

    with filename.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)

        # Header
        writer.writerow([
            "Student Name",
            "Roll Number",
            "Day",
            "Quiz Title",
            "Best Score",
            "Total Marks",
            "Percentage (%)",
            "Result",
            "Total Attempts",
            "First Attempt",
            "Last Attempt",
        ])

        # Data
        for r in rows:
            writer.writerow([
                r[0],                                    # name
                r[1],                                    # roll
                r[2],                                    # day
                r[3],                                    # title
                r[4],                                    # best score
                r[5],                                    # total
                r[6],                                    # percentage
                r[7],                                    # pass/fail
                r[8],                                    # attempts
                r[9].strftime("%Y-%m-%d %H:%M") if r[9] else "",
                r[10].strftime("%Y-%m-%d %H:%M") if r[10] else "",
            ])

    print(f"\n  ✅ CSV exported!")
    print(f"  📁 File: {filename}")
    print(f"  📊 {len(rows)} student records exported")


# ──────────────────────────────────────────────
# Leaderboard
# ──────────────────────────────────────────────
def show_leaderboard(conn, day: int):
    """Day ka leaderboard dikhao."""
    cur = conn.cursor()
    cur.execute("""
        SELECT
            ROW_NUMBER() OVER (ORDER BY MAX(qa.score) DESC) as rank,
            qa.student_name,
            qa.roll_number,
            MAX(qa.score) as best_score,
            CASE WHEN MAX(qa.score) >= %s THEN '✅ Pass' ELSE '❌ Fail' END as result
        FROM quiz_attempts qa
        JOIN quizzes q ON q.id = qa.quiz_id
        WHERE q.day = %s
        GROUP BY qa.student_name, qa.roll_number
        ORDER BY best_score DESC
        LIMIT 20;
    """, (PASSING_MARKS, day))
    rows = cur.fetchall()
    cur.close()

    clear()
    print("=" * 60)
    print(f"  🏆 Day {day} Leaderboard")
    print("=" * 60)
    print()
    print(f"  {'Rank':<5} {'Name':<20} {'Roll':<10} {'Score':<8} {'Result'}")
    print(f"  {'─'*55}")

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for r in rows:
        rank   = int(r[0])
        medal  = medals.get(rank, f"#{rank}")
        print(f"  {medal:<5} {r[1]:<20} {r[2]:<10} {r[3]}/{TOTAL_QUESTIONS:<6} {r[4]}")

    if not rows:
        print("  Abhi tak kisi ne quiz nahi di!")

    print()


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Student Quiz Attempt + Teacher CSV Export"
    )
    parser.add_argument("--day",         type=int, default=None, help="Day number (e.g. 1)")
    parser.add_argument("--export",      action="store_true",    help="Teacher: CSV export karo")
    parser.add_argument("--leaderboard", type=int, default=None, help="Day leaderboard dekho")
    return parser.parse_args()


def main():
    args = parse_args()

    try:
        conn = connect_db()
    except ConnectionError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    # Leaderboard
    if args.leaderboard:
        show_leaderboard(conn, args.leaderboard)

    # CSV Export
    elif args.export:
        print("\n📊 CSV Export kar raha hun …")
        export_csv(conn, day=args.day)

    # Quiz attempt
    elif args.day:
        run_quiz(conn, args.day)

    else:
        print("\n⚠️  Kuch specify nahi kiya!")
        print("   Student  : python quiz_attempt.py --day 1")
        print("   Export   : python quiz_attempt.py --export")
        print("   Export D1: python quiz_attempt.py --export --day 1")
        print("   Board    : python quiz_attempt.py --leaderboard 1")

    conn.close()


if __name__ == "__main__":
    main()
