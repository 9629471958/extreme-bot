import asyncio
import json
import os
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineQuery, InlineQueryResultArticle, InputTextMessageContent
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.client.default import DefaultBotProperties
from dotenv import load_dotenv
import aiosqlite

# =====================
# Конфиг
# =====================
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не найден. Проверьте .env")

ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
RATE_LIMIT_SECONDS = int(os.getenv("RATE_LIMIT_SECONDS", "5"))  # кулдаун для генерации

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()

PREFS_FILE = Path("prefs.json")
DB_PATH = "extreme.db"

# =====================
# Модель активности
# =====================
@dataclass
class Activity:
    id: str
    title: str
    category: str  # air | water | land | winter | urban
    level: int     # 1=light, 2=medium, 3=hard
    description: str

LEVEL_LABEL = {1: "Лайт", 2: "Средний", 3: "Хард"}
CATEGORY_LABEL = {
    "any": "Любая",
    "air": "Воздух",
    "water": "Вода",
    "land": "Земля",
    "winter": "Зима",
    "urban": "Город",
}

SAFETY_NOTE = (
    "<b>Внимание:</b> Любая активность выполняется на ваш риск. "
    "Оценивайте здоровье и погоду, соблюдайте законы и используйте "
    "сертифицированное снаряжение/услуги инструкторов."
)

HELP_TEXT = (
    "🧭 <b>Помощь</b>\n\n"
    "• /start — открыть меню\n"
    "• /menu — настройки (категория/уровень)\n"
    "• /random — сгенерировать активность по твоим фильтрам\n"
    "• /profile — твои фильтры и счётчик\n"
    "• /top — топ самых частых идей\n"
    "• /help — эта справка\n\n"
    "Inline: в любом чате начни набирать @твой_бот идея\n\n"
    f"{SAFETY_NOTE}"
)

# =====================
# База активностей
# =====================
ACTIVITIES: List[Activity] = [
    Activity("indoor_sky", "Аэротруба (indoor skydiving)", "air", 1, "Полет в аэротрубе с инструктором."),
    Activity("tandem_para", "Параплан в тандеме", "air", 2, "Спокойный полёт с инструктором."),
    Activity("tandem_skydive", "Тандемный прыжок с парашютом", "air", 3, "Прыжок с самолёта с инструктором."),
    Activity("kayak_flat", "Каякинг по спокойной воде", "water", 1, "Прогулка на озере/реке."),
    Activity("rafting", "Рафтинг с гидом", "water", 2, "Сплав по бурной воде в команде."),
    Activity("coasteering", "Костиринг у берега", "water", 2, "Лёгкое лазание по берегу + прыжки в воду (с гидом)."),
    Activity("climb_gym", "Скалодром (боулдеринг)", "land", 1, "Безопасное знакомство с лазанием."),
    Activity("via_ferrata", "Виа феррата", "land", 2, "Маршрут по скале с тросовой страховкой."),
    Activity("mtb_park", "MTB даунхилл (байк-парк)", "land", 3, "Спуск на МТБ по трассам в защите."),
    Activity("snow_school", "Урок сноуборда", "winter", 1, "Базовые стойки и остановки."),
    Activity("ice_climb", "Ледолазание с гидом", "winter", 3, "Ледовые маршруты только с инструктором."),
    Activity("parkour_gym", "Паркур в зале (начальный)", "urban", 1, "Прыжки и приземления в безопасной среде."),
    Activity("rope_course", "Верёвочный парк (верхний уровень)", "urban", 2, "Полоса препятствий на высоте."),
]

# =====================
# prefs.json (фильтры)
# =====================
def load_prefs() -> Dict[str, Any]:
    if PREFS_FILE.exists():
        try:
            return json.loads(PREFS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_prefs(data: Dict[str, Any]) -> None:
    PREFS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def get_user_prefs(user_id: int) -> Dict[str, Any]:
    data = load_prefs()
    return data.get(str(user_id), {"category": "any", "level": 0, "generated": 0})

def set_user_prefs(user_id: int, **kwargs) -> Dict[str, Any]:
    data = load_prefs()
    uid = str(user_id)
    cur = data.get(uid, {"category": "any", "level": 0, "generated": 0})
    cur.update({k: v for k, v in kwargs.items() if v is not None})
    data[uid] = cur
    save_prefs(data)
    return cur

def inc_generated(user_id: int) -> Dict[str, Any]:
    data = load_prefs()
    uid = str(user_id)
    cur = data.get(uid, {"category": "any", "level": 0, "generated": 0})
    cur["generated"] = int(cur.get("generated", 0)) + 1
    data[uid] = cur
    save_prefs(data)
    return cur

# =====================
# SQLite: события генераций
# =====================
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            activity_id TEXT NOT NULL,
            ts INTEGER NOT NULL
        );""")
        await db.commit()

async def log_event(user_id: int, activity_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO events(user_id, activity_id, ts) VALUES(?,?,?)",
                         (user_id, activity_id, int(time.time())))
        await db.commit()

async def get_user_count(user_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM events WHERE user_id=?", (user_id,))
        (n,) = await cur.fetchone()
        return int(n or 0)

async def top_activities(limit: int = 5) -> List[Tuple[str, int]]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            SELECT activity_id, COUNT(*) as cnt
            FROM events
            GROUP BY activity_id
            ORDER BY cnt DESC
            LIMIT ?;
        """, (limit,))
        rows = await cur.fetchall()
        return [(r[0], r[1]) for r in rows]

async def global_stats() -> Dict[str, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM events")
        (total,) = await cur.fetchone()
        return {"total": int(total or 0)}

# =====================
# Анти-спам (кулдаун)
# =====================
_last_request: Dict[int, float] = {}  # user_id -> timestamp

def check_cooldown(user_id: int) -> Optional[int]:
    """Вернёт оставшиеся секунды ожидания или None, если можно выполнять."""
    now = time.time()
    last = _last_request.get(user_id, 0)
    wait = RATE_LIMIT_SECONDS - int(now - last)
    if wait > 0:
        return wait
    _last_request[user_id] = now
    return None

# =====================
# Клавиатуры
# =====================
def main_menu_kb(prefs: Dict[str, Any]) -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    cat = prefs.get("category", "any")
    lvl = int(prefs.get("level", 0))
    kb.button(text=f"Категория: {CATEGORY_LABEL.get(cat, 'Любая')}", callback_data="menu:cat")
    lvl_label = "Любой" if lvl == 0 else LEVEL_LABEL.get(lvl, str(lvl))
    kb.button(text=f"Уровень: {lvl_label}", callback_data="menu:lvl")
    kb.button(text="🎲 Сгенерировать сейчас", callback_data="rnd")
    kb.button(text="⭐ Новичок", callback_data="preset:beginner")
    kb.button(text="🌊 Вода-Лайт", callback_data="preset:water1")
    kb.button(text="🪂 Воздух-Средний", callback_data="preset:air2")
    kb.button(text="♻️ Сбросить фильтры", callback_data="preset:reset")
    kb.adjust(1)
    return kb

def categories_kb() -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    for key in ["any", "air", "water", "land", "winter", "urban"]:
        kb.button(text=CATEGORY_LABEL[key], callback_data=f"cat:{key}")
    kb.button(text="⬅️ Назад", callback_data="back:menu")
    kb.adjust(2)
    return kb

def levels_kb() -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    kb.button(text="Любой", callback_data="lvl:0")
    kb.button(text="Лайт", callback_data="lvl:1")
    kb.button(text="Средний", callback_data="lvl:2")
    kb.button(text="Хард", callback_data="lvl:3")
    kb.button(text="⬅️ Назад", callback_data="back:menu")
    kb.adjust(2)
    return kb

# =====================
# Логика
# =====================
def pick_activity(prefs: Dict[str, Any]) -> Optional[Activity]:
    cat = prefs.get("category", "any")
    lvl = int(prefs.get("level", 0))
    pool = [a for a in ACTIVITIES if (cat == "any" or a.category == cat) and (lvl == 0 or a.level == lvl)]
    if not pool:
        return None
    return random.choice(pool)

def format_activity(a: Activity) -> str:
    return (
        f"<b>{a.title}</b>\n"
        f"Категория: {CATEGORY_LABEL.get(a.category, a.category)}\n"
        f"Уровень: {LEVEL_LABEL.get(a.level, a.level)}\n\n"
        f"{a.description}\n\n{SAFETY_NOTE}"
    )

def find_activity_by_id(aid: str) -> Optional[Activity]:
    for a in ACTIVITIES:
        if a.id == aid:
            return a
    return None

# =====================
# Хэндлеры
# =====================
@dp.message(CommandStart())
async def on_start(m: Message):
    prefs = get_user_prefs(m.from_user.id)
    await m.answer(
        "Привет! Я <b>Бот экстремала</b> 🤘\n"
        "Выбери категорию и уровень — или сразу жми ‘Сгенерировать сейчас’.",
        reply_markup=main_menu_kb(prefs).as_markup(),
    )

@dp.message(Command("help"))
async def on_help(m: Message):
    await m.answer(HELP_TEXT)

@dp.message(Command("menu"))
async def on_menu(m: Message):
    prefs = get_user_prefs(m.from_user.id)
    await m.answer("Меню настроек:", reply_markup=main_menu_kb(prefs).as_markup())

@dp.message(Command("profile"))
async def on_profile(m: Message):
    p = get_user_prefs(m.from_user.id)
    lvl_label = "Любой" if int(p.get("level", 0)) == 0 else LEVEL_LABEL.get(int(p["level"]), str(p["level"]))
    user_total = await get_user_count(m.from_user.id)
    text = (
        "<b>Твой профиль</b>\n\n"
        f"Категория: {CATEGORY_LABEL.get(p.get('category','any'))}\n"
        f"Уровень: {lvl_label}\n"
        f"Сгенерировано идей (локально): {int(p.get('generated', 0))}\n"
        f"Сгенерировано идей (в БД): {user_total}\n"
    )
    await m.answer(text, reply_markup=main_menu_kb(p).as_markup())

@dp.message(Command("random"))
async def on_random_cmd(m: Message):
    wait = check_cooldown(m.from_user.id)
    if wait is not None:
        await m.answer(f"Секунду! Подожди ещё {wait} с и попробуй снова 🙂")
        return

    prefs = get_user_prefs(m.from_user.id)
    a = pick_activity(prefs)
    if not a:
        await m.answer("По выбранным фильтрам ничего не нашлось. Поставь ‘Любая’ категория или ‘Любой’ уровень.")
    else:
        inc_generated(m.from_user.id)
        await log_event(m.from_user.id, a.id)
        await m.answer(format_activity(a))

@dp.message(Command("top"))
async def on_top(m: Message):
    rows = await top_activities(limit=5)
    if not rows:
        await m.answer("Пока нет статистики. Сгенерируй первую идею!")
        return
    lines = []
    for aid, cnt in rows:
        a = find_activity_by_id(aid)
        title = a.title if a else aid
        lines.append(f"• {title} — {cnt}")
    await m.answer("<b>Топ идей</b>\n\n" + "\n".join(lines))

@dp.message(Command("stats"))
async def on_stats(m: Message):
    if ADMIN_ID and m.from_user.id != ADMIN_ID:
        await m.answer("Команда доступна только администратору.")
        return
    g = await global_stats()
    await m.answer(f"📊 <b>Глобальная статистика</b>\n\nВсего генераций: {g['total']}")

@dp.callback_query(F.data == "menu:cat")
async def cb_menu_cat(c: CallbackQuery):
    await c.message.edit_text("Выбери категорию:", reply_markup=categories_kb().as_markup())
    await c.answer()

@dp.callback_query(F.data == "menu:lvl")
async def cb_menu_lvl(c: CallbackQuery):
    await c.message.edit_text("Выбери уровень сложности:", reply_markup=levels_kb().as_markup())
    await c.answer()

@dp.callback_query(F.data.startswith("cat:"))
async def cb_set_cat(c: CallbackQuery):
    cat = c.data.split(":", 1)[1]
    prefs = set_user_prefs(c.from_user.id, category=cat)
    await c.message.edit_text(
        f"Категория сохранена: <b>{CATEGORY_LABEL.get(cat, cat)}</b>\n"
        f"Теперь можешь выбрать уровень или сразу генерировать.",
        reply_markup=main_menu_kb(prefs).as_markup(),
    )
    await c.answer("Категория обновлена")

@dp.callback_query(F.data.startswith("lvl:"))
async def cb_set_lvl(c: CallbackQuery):
    lvl = int(c.data.split(":", 1)[1])
    prefs = set_user_prefs(c.from_user.id, level=lvl)
    lvl_label = "Любой" if lvl == 0 else LEVEL_LABEL.get(lvl, str(lvl))
    await c.message.edit_text(
        f"Уровень сохранён: <b>{lvl_label}</b>\nГотово! Жми ‘Сгенерировать сейчас’.",
        reply_markup=main_menu_kb(prefs).as_markup(),
    )
    await c.answer("Уровень обновлён")

@dp.callback_query(F.data == "rnd")
async def cb_random(c: CallbackQuery):
    wait = check_cooldown(c.from_user.id)
    if wait is not None:
        await c.answer(f"Подожди {wait} с", show_alert=False)
        return

    prefs = get_user_prefs(c.from_user.id)
    a = pick_activity(prefs)
    if not a:
        await c.message.answer("По выбранным фильтрам ничего не нашлось. Поставь ‘Любая’ категория или ‘Любой’ уровень.")
    else:
        inc_generated(c.from_user.id)
        await log_event(c.from_user.id, a.id)
        await c.message.answer(format_activity(a))
    await c.answer()

# ===== Inline режим =====
@dp.inline_query()
async def on_inline(q: InlineQuery):
    user_id = q.from_user.id
    # кулдаун и для inline (не блокируем, просто не логируем, если рано)
    can_log = check_cooldown(user_id) is None

    prefs = get_user_prefs(user_id)
    a = pick_activity(prefs) or random.choice(ACTIVITIES)

    text = format_activity(a)
    results = [
        InlineQueryResultArticle(
            id=a.id,
            title=f"{a.title} ({LEVEL_LABEL.get(a.level)})",
            description=f"{CATEGORY_LABEL.get(a.category)} • нажми, чтобы отправить",
            input_message_content=InputTextMessageContent(message_text=text, parse_mode="HTML")
        )
    ]

    # логируем только если кулдаун прошёл (чтобы не спамить БД при пролистывании inline)
    if can_log:
        inc_generated(user_id)
        await log_event(user_id, a.id)

    await q.answer(results=results, cache_time=1, is_personal=True)

# =====================
# Точка входа
# =====================
async def main():
    await init_db()
    # Удаляем webhook, чтобы long polling не конфликтовал
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

