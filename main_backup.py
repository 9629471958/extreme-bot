import asyncio




def main_menu_kb() -> InlineKeyboardBuilder:
kb = InlineKeyboardBuilder()
kb.button(text="🎲 Рандом", callback_data="rnd")
kb.button(text="ℹ️ Безопасность", callback_data="safety")
kb.adjust(1)
return kb


# =====================
# Хэндлеры
# =====================


@dp.message(CommandStart())
async def on_start(m: Message):
await m.answer(
"Привет! Я <b>Бот экстремала</b> 🤘\n"
"Нажми ‘Рандом’, чтобы получить идею для безопасного экстрима, подходящую новичкам и не только.",
reply_markup=main_menu_kb().as_markup(),
)




@dp.message(Command("help"))
async def on_help(m: Message):
await m.answer(
"Доступные команды:\n"
"/start — стартовое меню\n"
"/random — выдать случайную активность\n\n"
"Дальше добавим выбор категории/уровня через кнопки.",
reply_markup=main_menu_kb().as_markup(),
)




@dp.message(Command("random"))
async def on_random(m: Message):
a = random.choice(ACTIVITIES)
await m.answer(format_activity(a))




@dp.callback_query(F.data == "rnd")
async def cb_random(c: CallbackQuery):
a = random.choice(ACTIVITIES)
await c.message.answer(format_activity(a))
await c.answer()




@dp.callback_query(F.data == "safety")
async def cb_safety(c: CallbackQuery):
await c.message.answer(SAFETY_NOTE)
await c.answer()




async def main():
await dp.start_polling(bot)




if __name__ == "__main__":
asyncio.run(main())
