from collections import defaultdict
import os
import random
from flask import Flask, render_template, request
import pymysql

app = Flask(__name__)


# データベース接続用の共通関数
def get_db_connection():
    return pymysql.connect(
        host="db",
        user="root",
        password="Password123",
        database="world_heritage_db",
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )


def _split_csv_set(raw_value):
    return {item.strip() for item in (raw_value or "").split(",") if item.strip()}


def select_dummy_choices(correct_item, all_heritages, dummy_count=3):
    """chapter と tag_others を優先軸とし、足りない分を国・登録基準で補完してダミーを選ぶ"""
    correct_id = correct_item["id"]
    correct_chapter = (correct_item.get("chapter") or "").strip()
    correct_tag = (correct_item.get("tag_others") or "").strip()
    correct_countries = _split_csv_set(correct_item.get("tag_country"))
    correct_criteria = _split_csv_set(correct_item.get("tag_criterion"))

    tier1_both = []        # chapter一致 かつ tag_others一致
    tier2_tag_only = []    # tag_others一致のみ
    tier2_chapter_only = []# chapter一致のみ
    tier3_fallback = []    # それ以外（国・基準スコアで補完）

    for h in all_heritages:
        if h["id"] == correct_id:
            continue

        h_name = h["heritage_name"]
        h_chapter = (h.get("chapter") or "").strip()
        h_tag = (h.get("tag_others") or "").strip()

        same_chapter = bool(correct_chapter and h_chapter == correct_chapter)
        same_tag = bool(correct_tag and h_tag == correct_tag)

        if same_chapter and same_tag:
            tier1_both.append(h_name)
        elif same_tag:
            tier2_tag_only.append(h_name)
        elif same_chapter:
            tier2_chapter_only.append(h_name)
        else:
            h_countries = _split_csv_set(h.get("tag_country"))
            h_criteria = _split_csv_set(h.get("tag_criterion"))

            score = 0
            if correct_countries & h_countries:
                score += 10
            common_criteria = correct_criteria & h_criteria
            if common_criteria:
                score += 5 * len(common_criteria)

            tier3_fallback.append((score, random.random(), h_name))

    selected = []
    seen = set()

    def pick_from_list(candidates):
        nonlocal selected, seen
        if len(selected) >= dummy_count:
            return
        pool = [name for name in candidates if name not in seen]
        if not pool:
            return
        needed = dummy_count - len(selected)
        chosen = random.sample(pool, k=min(needed, len(pool)))
        for name in chosen:
            selected.append(name)
            seen.add(name)

    # 1. 両方一致
    pick_from_list(tier1_both)

    # 2. 片方一致（系統一致 → 章一致の順で補完）
    pick_from_list(tier2_tag_only)
    pick_from_list(tier2_chapter_only)

    # 3. それでも足りなければ国・登録基準のスコア上位プールから補完
    if len(selected) < dummy_count and tier3_fallback:
        tier3_fallback.sort(key=lambda x: (x[0], x[1]), reverse=True)
        fallback_pool = [item[2] for item in tier3_fallback[:12]]
        pick_from_list(fallback_pool)

    # 万が一それでも足りない場合の最終保険
    if len(selected) < dummy_count:
        remaining = [
            h["heritage_name"]
            for h in all_heritages
            if h["id"] != correct_id and h["heritage_name"] not in seen
        ]
        pick_from_list(remaining)

    return selected[:dummy_count]


# 1. トップページ：世界遺産データの一覧表示（チャプターごとにID順を維持してグループ化）
@app.route("/")
def index():
    chapters_data = []
    total_count = 0
    try:
        connection = get_db_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM heritage_questions_grade2 ORDER BY id ASC")
            heritages = cursor.fetchall()
        connection.close()

        total_count = len(heritages)
        grouped_chapters = defaultdict(list)
        for row in heritages:
            grouped_chapters[row["chapter"]].append(row)

        chapters_data = [
            {"chapter": chapter_name, "heritages": items}
            for chapter_name, items in grouped_chapters.items()
        ]
        db_status = "MySQLデータベースへの接続に成功しました！"
    except Exception as e:
        db_status = f"データベース接続エラー: {e}"

    return render_template(
        "index.html",
        db_status=db_status,
        chapters_data=chapters_data,
        total_count=total_count,
    )


# 2. クイズページ：10 / 30 / 60問の模擬試験モード ＋ chapter & tag_others 優先のダミー生成
@app.route("/quiz")
def quiz():
    heritages = []
    try:
        connection = get_db_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM heritage_questions_grade2")
            heritages = cursor.fetchall()
        connection.close()
    except Exception as e:
        return f"データベースエラー: {e}"

    if not heritages:
        return "データが登録されていません。"

    try:
        question_count = int(request.args.get("count", 10))
    except ValueError:
        question_count = 10

    if question_count not in (10, 30, 60):
        question_count = 10

    actual_count = min(question_count, len(heritages))
    sampled_items = random.sample(heritages, k=actual_count)

    questions = []
    for correct_item in sampled_items:
        selected_dummies = select_dummy_choices(correct_item, heritages, dummy_count=3)
        choices = selected_dummies + [correct_item["heritage_name"]]
        random.shuffle(choices)

        questions.append(
            {
                "correct_item": correct_item,
                "choices": choices,
            }
        )

    return render_template(
        "quiz.html",
        questions=questions,
        question_count=actual_count,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
