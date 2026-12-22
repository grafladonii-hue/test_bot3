import os
import json
import re
import logging
import asyncio
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from google import genai
from PIL import Image
import psycopg2
from psycopg2.extras import Json
from pydantic import BaseModel
from typing import List, Optional

logging.basicConfig(level=logging.INFO)

TOKEN = "8788215308:AAFGK4OTUNWF270bbCup4zDjadvX2AsxGM0"
if not TOKEN:
    raise RuntimeError("BOT_TOKEN топилмади!")

GROUP_ID = -1003919402335
WEB_APP_URL = "https://test-mini-app-3.vercel.app"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
REQUIRED_AMOUNT = 100000

gemini_client = (
    genai.Client(api_key=GEMINI_API_KEY)
    if GEMINI_API_KEY else None
)

# PostgreSQL VPS
DB_HOST = "localhost"
DB_NAME = "appdb"
DB_USER = "appuser"
DB_PASSWORD = "StrongPass2026"
DB_PORT = 5433

if not DB_PASSWORD:
    raise RuntimeError("POSTGRES_PASSWORD топилмади!")


def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        port=DB_PORT,
        connect_timeout=10
    )


BASE_DIR = Path(__file__).resolve().parent

bot = Bot(token=TOKEN)
dp = Dispatcher()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def clean_txn_id(txn_id) -> str:
    if not txn_id:
        return ""

    cleaned = re.sub(
        r'[^a-zA-Z0-9]', '', str(txn_id)
    ).strip().lower()

    if cleaned in [
        "null", "none", "undefined",
        "false", "true", ""
    ]:
        return ""

    return cleaned


def is_user_approved(user_id: int) -> bool:
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT user_id FROM approved_users WHERE user_id = %s",
                    (user_id,)
                )
                return cur.fetchone() is not None

    except Exception as e:
        logging.error(f"PostgreSQL хатоси: {e}")
        return False


def save_approved_user(user_id: int):
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO approved_users (user_id)
                    VALUES (%s)
                    ON CONFLICT DO NOTHING
                    """,
                    (user_id,)
                )

    except Exception as e:
        logging.error(f"VIP сақлаш хатоси: {e}")


async def check_telegram_membership(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=GROUP_ID, user_id=user_id)
        if member.status in ["creator", "administrator", "member"]:
            return True
    except Exception as e:
        logging.error(f"Гуруҳ аъзолигини текшириш хатоси: {e}")
    return False


async def is_user_vip(user_id: int) -> bool:
    if str(user_id) == "644092713":
        return True
    
    if is_user_approved(user_id):
        return True
        
    if await check_telegram_membership(user_id):
        save_approved_user(user_id)
        return True
        
    return False


@app.get("/api/check-vip/{user_id}")
async def check_vip_status(user_id: int):
    try:
        is_vip = await is_user_vip(user_id)
        return {"is_vip": is_vip}
    except Exception as e:
        logging.error(f"VIP tekshirish API хатоси: {e}")
        return {"is_vip": False}


@app.get("/api/tests")
def get_tests():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, test_id, reading_text,
                           image_url, question, options,
                           correct, test_title, subject
                    FROM questions
                    ORDER BY id
                """)
                rows = cur.fetchall()

        tests_dict = {}

        for row in rows:
            (
                q_id, test_id, reading_text,
                image_url, question_text,
                options, correct_opt, test_title, subject
            ) = row

            t_key = str(test_id)

            if t_key not in tests_dict:
                tests_dict[t_key] = {
                    "title": test_title or f"Demo test ({t_key})",
                    "subject": subject or "Rus tili",
                    "questions": []
                }

            if isinstance(options, str):
                try:
                    options = json.loads(options)
                except Exception:
                    options = []

            tests_dict[t_key]["questions"].append({
                "id": q_id,
                "reading_text": reading_text,
                "readingText": reading_text,
                "image_url": image_url,
                "imageUrl": image_url,
                "question": question_text,
                "question_text": question_text,
                "options": options,
                "correct": correct_opt,
                "correct_option": correct_opt
            })

        return tests_dict

    except Exception as e:
        logging.error(f"Тестларни ўқиш хатоси: {e}")
        return JSONResponse(
            {"error": str(e)},
            status_code=500
        )

@app.get("/api/test-list")
def get_test_list():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT
                        test_id,
                        COALESCE(MAX(test_title), 'Demo test') AS title,
                        COUNT(*) AS question_count,
                        COALESCE(MAX(subject), 'Rus tili') AS subject
                    FROM questions
                    GROUP BY test_id
                    ORDER BY MIN(id)
                """)
                rows = cur.fetchall()

        return {
            str(row[0]): {
                "title": row[1],
                "question_count": row[2],
                "subject": row[3]
            }
            for row in rows
        }

    except Exception as e:
        logging.error(f"Тестлар рўйхатини олиш хатоси: {e}")
        return JSONResponse(
            {"error": str(e)},
            status_code=500
        )

class QuestionModel(BaseModel):
    test_id: str
    test_title: Optional[str] = "Demo test"
    subject: Optional[str] = "Rus tili"
    reading_text: Optional[str] = ""
    image_url: Optional[str] = ""
    question: str
    options: List[str]
    correct: int

@app.get("/api/tests/{test_id}")
def get_test_by_id(test_id: str):
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, test_id, reading_text, image_url,
                           question, options, correct, test_title, subject
                    FROM questions
                    WHERE test_id = %s
                    ORDER BY id
                """, (test_id,))
                rows = cur.fetchall()

        if not rows:
            return JSONResponse(
                {"error": "Тест топилмади"},
                status_code=404
            )

        questions = []
        for row in rows:
            (q_id, _, reading_text, image_url,
             question_text, options, correct_opt, test_title, subject) = row

            if isinstance(options, str):
                options = json.loads(options)

            questions.append({
                "id": q_id,
                "reading_text": reading_text,
                "readingText": reading_text,
                "image_url": image_url,
                "imageUrl": image_url,
                "question": question_text,
                "question_text": question_text,
                "options": options,
                "correct": correct_opt,
                "correct_option": correct_opt
            })

        return {
            "title": rows[0][7] or f"Demo test ({test_id})",
            "subject": rows[0][8] or "Rus tili",
            "questions": questions
        }

    except Exception as e:
        logging.error(f"Тестни юклаш хатоси: {e}")
        return JSONResponse(
            {"error": str(e)},
            status_code=500
        )

@app.post("/api/save")
async def save_question(q: QuestionModel):
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO questions (
                        test_id, reading_text, image_url,
                        question, options, correct, test_title, subject
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    q.test_id,
                    q.reading_text,
                    q.image_url,
                    q.question,
                    Json(q.options),
                    q.correct,
                    q.test_title,
                    q.subject
                ))

        return {
            "status": "success",
            "message": "Savol muvaffaqiyatli qo'shildi"
        }

    except Exception as e:
        logging.error(f"Саволни сақлаш хатоси: {e}")
        return JSONResponse(
            {"status": "error", "message": str(e)},
            status_code=500
        )


@app.delete("/api/delete/{question_id}")
async def delete_question(question_id: int):
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM questions WHERE id = %s",
                    (question_id,)
                )

        return {
            "status": "success",
            "message": "Savol o'chirildi"
        }

    except Exception as e:
        logging.error(f"Саволни ўчириш хатоси: {e}")
        return JSONResponse(
            {"status": "error", "message": str(e)},
            status_code=500
        )


@app.get("/api/leaderboard")
def get_leaderboard():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS results (
                        id SERIAL PRIMARY KEY,
                        user_name TEXT,
                        score INT,
                        percent INT
                    )
                """)
                conn.commit()

                cur.execute("""
                    SELECT user_name, score, percent 
                    FROM results 
                    ORDER BY score DESC 
                    LIMIT 50
                """)
                rows = cur.fetchall()
        
        result = []
        for row in rows:
            result.append({
                "name": row[0],
                "score": row[1],
                "percent": row[2]
            })
        return result
    except Exception as e:
        logging.error(f"Reytingni olishda xatolik: {e}")
        return []


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    if message.chat.type != "private":
        return

    user_id = message.from_user.id
    is_vip = await is_user_vip(user_id)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚀 Иловани очиш (Mini App)",
                    web_app=WebAppInfo(url=WEB_APP_URL)
                )
            ]
        ]
    )

    if is_vip:
        await message.answer(
            "Ассалому алайкум! Сизда **VIP обуна фаол** ✅\n\n"
            "Барча тестлар ва имкониятлардан "
            "чекловларсиз фойдаланишингиз мумкин.",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )
    else:
        await message.answer(
            "Ассалому алайкум! Demotestlar.uz платформасига "
            "хуш келибсиз.\n\n"
            "Дастлабки **3 та тест бепул** тақдим этилади.\n\n"
            "🔒 Барча тестларни очиш учун ёпиқ гуруҳимиз "
            "аъзоси бўлинг ёки 100 000 сўм тўлов қилинг.\n\n"
            "💳 **Карта рақами:** `9860120155197128`\n"
            "👤 **Қабул қилувчи:** Бахтиёр Каржабов",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )


@dp.message(F.photo)
async def handle_payment_screenshot(message: types.Message):
    if message.chat.type != "private":
        return

    user_id = message.from_user.id

    if await is_user_vip(user_id):
        await message.answer(
            "Сизда аллақачон фаол VIP обуна мавжуд! ✅"
        )
        return

    photo = message.photo[-1]
    processing_msg = await message.answer(
        "⏳ Чек сунъий интеллект орқали текширилмоқда..."
    )

    try:
        if not gemini_client:
            await processing_msg.edit_text(
                "Gemini API калити созланмаган."
            )
            return

        file_info = await bot.get_file(photo.file_id)
        downloaded_file = await bot.download_file(
            file_info.file_path
        )

        image = Image.open(downloaded_file)

        prompt = (
            "Read this payment receipt. Extract the numeric amount paid "
            "and return ONLY raw JSON without markdown: "
            '{"amount": 0}'
        )

        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[image, prompt]
        )

        res_text = response.text.strip()
        res_text = re.sub(r"```json|```", "", res_text).strip()
        
        data = json.loads(res_text)
        amount = int(data.get("amount", 0))

        if amount >= REQUIRED_AMOUNT:
            save_approved_user(user_id)
            await processing_msg.edit_text(
                "✅ **Тўлов муваффақиятли тасдиқланди!**\n\n"
                "Сизга автоматик равишда **VIP обуна** берилди. "
                "Энди иловани очиб, барча тестлардан чекловларсиз фойдаланишингиз мумкин! 🚀",
                parse_mode="Markdown"
            )
        else:
            await processing_msg.edit_text(
                f"❌ Чекдаги сумма етарли эмас ёки тўловни аниқлаб бўлмади (Аниқланди: {amount} сўм).\n\n"
                "Тўлов миқдори камида **100 000 сўм** бўлиши керак. "
                "Агар хатолик деб ҳисобласангиз, админга мурожаат қилинг."
            )

    except Exception as e:
        logging.error(f"Чекни таҳлил қилиш хатоси: {e}")
        await processing_msg.edit_text(
            "Чекни ўқишда хатолик юз берди. Илтимос, чекни янада аниқроқ қилиб қайта юборинг ёки админ билан боғланинг."
        )


@app.get("/")
async def root():
    return JSONResponse({
        "status": "Bot va API muvaffaqiyatli ishlamoqda"
    })


if __name__ == "__main__":
    import uvicorn

    async def main():
        await bot.delete_webhook(drop_pending_updates=True)

        logging.info(
            "Webhook ўчирилди. Bot ва API ишга тушмоқда..."
        )

        config = uvicorn.Config(
            app=app,
            host="0.0.0.0",
            port=8000,
            log_level="info"
        )

        server = uvicorn.Server(config)

        await asyncio.gather(
            server.serve(),
            dp.start_polling(bot)
        )

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Сервер тўхтатилди.")
