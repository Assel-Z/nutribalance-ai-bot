"""
NutriBalance AI — Telegram Bot
Персональный ИИ-помощник по питанию и КБЖУ
"""

import os
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ConversationHandler, ContextTypes, filters
)
import anthropic

# ──────────────────────────────────────────────
# Логирование
# ──────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Состояния анкеты
# ──────────────────────────────────────────────
ASK_SEX, ASK_AGE, ASK_HEIGHT, ASK_WEIGHT, ASK_ACTIVITY, ASK_GOAL = range(6)

# ──────────────────────────────────────────────
# Константы
# ──────────────────────────────────────────────
ACTIVITY_OPTIONS = {
    "🛋 Сидячий":        1.20,
    "🚶 Лёгкая":         1.375,
    "🏃 Умеренная":      1.55,
    "💪 Высокая":        1.725,
    "🔥 Очень высокая":  1.90,
}

GOAL_OPTIONS = {
    "⬇️ Похудение":      "похудение",
    "⚖️ Поддержание":    "поддержание",
    "⬆️ Набор массы":    "набор",
    "🏋️ Спорт/рельеф":  "спорт",
}

MACRO_RATIOS = {
    "похудение":   (0.35, 0.25, 0.40),
    "поддержание": (0.25, 0.30, 0.45),
    "набор":       (0.30, 0.25, 0.45),
    "спорт":       (0.35, 0.20, 0.45),
}

GOAL_MULTIPLIERS = {
    "похудение":   0.80,
    "поддержание": 1.00,
    "набор":       1.10,
    "спорт":       1.00,
}

MAX_HISTORY = 20  # сообщений в истории (F-07)

# ──────────────────────────────────────────────
# Расчёт КБЖУ (формула Миффлина-Сан Жеора)
# ──────────────────────────────────────────────
def calculate_kbzhu(sex: str, age: int, height: int, weight: float,
                    activity: str, goal: str) -> dict:
    # BMR
    if sex == "мужской":
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age - 161

    # TDEE
    coef = ACTIVITY_OPTIONS.get(activity, 1.375)
    tdee = bmr * coef

    # Корректировка по цели
    goal_key = GOAL_OPTIONS.get(goal, "поддержание")
    kcal = round(tdee * GOAL_MULTIPLIERS[goal_key])

    # Макросы
    p_ratio, f_ratio, c_ratio = MACRO_RATIOS[goal_key]
    proteins = round(kcal * p_ratio / 4)
    fats     = round(kcal * f_ratio / 9)
    carbs    = round(kcal * c_ratio / 4)

    return {
        "kcal":     kcal,
        "proteins": proteins,
        "fats":     fats,
        "carbs":    carbs,
        "bmr":      round(bmr),
        "tdee":     round(tdee),
        "goal_key": goal_key,
    }

# ──────────────────────────────────────────────
# Системный промпт
# ──────────────────────────────────────────────
def build_system_prompt(profile: dict, kbzhu: dict) -> str:
    return (
        "Ты профессиональный нутрициолог-помощник. Отвечай только на русском языке.\n\n"
        f"Параметры пользователя:\n"
        f"- Возраст: {profile['age']} лет, рост: {profile['height']} см, вес: {profile['weight']} кг\n"
        f"- Пол: {profile['sex']}, активность: {profile['activity']}\n"
        f"- Цель: {profile['goal']} ({kbzhu['goal_key']})\n"
        f"- Норма: {kbzhu['kcal']} ккал | "
        f"Б {kbzhu['proteins']}г | Ж {kbzhu['fats']}г | У {kbzhu['carbs']}г\n\n"
        "Правила:\n"
        "- Учитывай норму КБЖУ в каждом ответе\n"
        "- При составлении меню указывай КБЖУ каждого блюда\n"
        "- Отвечай кратко, структурированно (списки, эмодзи)\n"
        "- Максимум 400 слов\n"
        "- Придерживайся темы питания и здоровья; на другие темы вежливо отказывай\n"
        "- Не ставь диагнозы и не назначай лечение"
    )

# ──────────────────────────────────────────────
# Клавиатуры
# ──────────────────────────────────────────────
def main_keyboard():
    return ReplyKeyboardMarkup([
        [KeyboardButton("🍽 Меню на сегодня"), KeyboardButton("🌅 Что съесть утром?")],
        [KeyboardButton("💪 Источники белка"),  KeyboardButton("📋 Список продуктов")],
        [KeyboardButton("⚡ Как ускорить метаболизм?"), KeyboardButton("🔄 Изменить профиль")],
        [KeyboardButton("📊 Мой профиль")],
    ], resize_keyboard=True)

def sex_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👨 Мужской", callback_data="sex_мужской"),
         InlineKeyboardButton("👩 Женский", callback_data="sex_женский")]
    ])

def activity_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(k, callback_data=f"act_{k}")]
        for k in ACTIVITY_OPTIONS
    ])

def goal_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(k, callback_data=f"goal_{k}")]
        for k in GOAL_OPTIONS
    ])

# ──────────────────────────────────────────────
# /start — начало анкеты
# ──────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text(
        "👋 Привет! Я *NutriBalance AI* — твой персональный нутрициолог.\n\n"
        "За 30 секунд рассчитаю твою норму КБЖУ и буду отвечать на вопросы о питании.\n\n"
        "📝 Начнём анкету — укажи свой *пол*:",
        parse_mode="Markdown",
        reply_markup=sex_keyboard()
    )
    return ASK_SEX

# ──────────────────────────────────────────────
# Шаги анкеты
# ──────────────────────────────────────────────
async def ask_sex(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["sex"] = query.data.replace("sex_", "")
    await query.edit_message_text(
        f"✅ Пол: *{context.user_data['sex']}*\n\n"
        "🎂 Введи свой *возраст* (лет, число от 10 до 100):",
        parse_mode="Markdown"
    )
    return ASK_AGE

async def ask_age(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        age = int(update.message.text.strip())
        assert 10 <= age <= 100
    except (ValueError, AssertionError):
        await update.message.reply_text("⚠️ Введи возраст числом от 10 до 100:")
        return ASK_AGE
    context.user_data["age"] = age
    await update.message.reply_text(
        f"✅ Возраст: *{age} лет*\n\n"
        "📏 Введи свой *рост* (см, от 100 до 250):",
        parse_mode="Markdown"
    )
    return ASK_HEIGHT

async def ask_height(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        h = int(update.message.text.strip())
        assert 100 <= h <= 250
    except (ValueError, AssertionError):
        await update.message.reply_text("⚠️ Введи рост числом от 100 до 250 см:")
        return ASK_HEIGHT
    context.user_data["height"] = h
    await update.message.reply_text(
        f"✅ Рост: *{h} см*\n\n"
        "⚖️ Введи свой *вес* (кг, от 30 до 300):",
        parse_mode="Markdown"
    )
    return ASK_WEIGHT

async def ask_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        w = float(update.message.text.strip().replace(",", "."))
        assert 30 <= w <= 300
    except (ValueError, AssertionError):
        await update.message.reply_text("⚠️ Введи вес числом от 30 до 300 кг:")
        return ASK_WEIGHT
    context.user_data["weight"] = w
    await update.message.reply_text(
        f"✅ Вес: *{w} кг*\n\n"
        "🏃 Укажи *уровень физической активности*:",
        parse_mode="Markdown",
        reply_markup=activity_keyboard()
    )
    return ASK_ACTIVITY

async def ask_activity(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    activity = query.data.replace("act_", "")
    context.user_data["activity"] = activity
    await query.edit_message_text(
        f"✅ Активность: *{activity}*\n\n"
        "🎯 Укажи свою *цель*:",
        parse_mode="Markdown",
        reply_markup=goal_keyboard()
    )
    return ASK_GOAL

async def ask_goal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    goal = query.data.replace("goal_", "")
    context.user_data["goal"] = goal
    context.user_data["history"] = []  # очищаем историю

    profile = context.user_data
    kbzhu = calculate_kbzhu(
        profile["sex"], profile["age"], profile["height"],
        profile["weight"], profile["activity"], profile["goal"]
    )
    context.user_data["kbzhu"] = kbzhu

    bar = build_macro_bar(kbzhu)

    await query.edit_message_text(
        f"🎉 *Твоя персональная норма КБЖУ готова!*\n\n"
        f"🔥 Калории:   *{kbzhu['kcal']} ккал/день*\n"
        f"🥩 Белки:     *{kbzhu['proteins']} г*\n"
        f"🥑 Жиры:      *{kbzhu['fats']} г*\n"
        f"🍚 Углеводы:  *{kbzhu['carbs']} г*\n\n"
        f"{bar}\n\n"
        f"_БМР (покой): {kbzhu['bmr']} ккал · TDEE: {kbzhu['tdee']} ккал_\n\n"
        "Теперь можешь задавать любые вопросы о питании 👇",
        parse_mode="Markdown"
    )
    await query.message.reply_text(
        "Выбери действие или напиши свой вопрос:",
        reply_markup=main_keyboard()
    )
    return ConversationHandler.END

# ──────────────────────────────────────────────
# Визуальный бар макросов
# ──────────────────────────────────────────────
def build_macro_bar(kbzhu: dict) -> str:
    total = kbzhu["proteins"] * 4 + kbzhu["fats"] * 9 + kbzhu["carbs"] * 4
    if total == 0:
        return ""
    p_pct = round(kbzhu["proteins"] * 4 / total * 100)
    f_pct = round(kbzhu["fats"] * 9 / total * 100)
    c_pct = 100 - p_pct - f_pct
    bar_len = 20
    p_bar = "🟦" * round(p_pct / 100 * bar_len)
    f_bar = "🟨" * round(f_pct / 100 * bar_len)
    c_bar = "🟩" * (bar_len - len(p_bar) - len(f_bar))
    return (
        f"{p_bar}{f_bar}{c_bar}\n"
        f"🟦 Б {p_pct}%  🟨 Ж {f_pct}%  🟩 У {c_pct}%"
    )

# ──────────────────────────────────────────────
# Показ профиля
# ──────────────────────────────────────────────
async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    profile = context.user_data
    kbzhu = profile.get("kbzhu")
    if not kbzhu:
        await update.message.reply_text(
            "❗ Профиль не заполнен. Нажми /start чтобы пройти анкету.",
            reply_markup=main_keyboard()
        )
        return

    bar = build_macro_bar(kbzhu)
    await update.message.reply_text(
        f"👤 *Твой профиль*\n\n"
        f"Пол: {profile['sex']} · Возраст: {profile['age']} лет\n"
        f"Рост: {profile['height']} см · Вес: {profile['weight']} кг\n"
        f"Активность: {profile['activity']}\n"
        f"Цель: {profile['goal']}\n\n"
        f"🔥 *{kbzhu['kcal']} ккал/день*\n"
        f"🥩 Белки: *{kbzhu['proteins']}г*  🥑 Жиры: *{kbzhu['fats']}г*  🍚 Углеводы: *{kbzhu['carbs']}г*\n\n"
        f"{bar}",
        parse_mode="Markdown",
        reply_markup=main_keyboard()
    )

# ──────────────────────────────────────────────
# Обработка сообщений → Claude API
# ──────────────────────────────────────────────
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()

    # Спец. кнопки
    if text == "📊 Мой профиль":
        await show_profile(update, context)
        return
    if text == "🔄 Изменить профиль":
        await cmd_start(update, context)
        return

    # Проверяем профиль
    profile = context.user_data
    kbzhu = profile.get("kbzhu")
    if not kbzhu:
        await update.message.reply_text(
            "❗ Сначала заполни анкету — нажми /start",
            reply_markup=main_keyboard()
        )
        return

    # История диалога
    history = profile.setdefault("history", [])
    history.append({"role": "user", "content": text})
    # Ограничение F-07: максимум MAX_HISTORY сообщений
    if len(history) > MAX_HISTORY:
        history = history[-MAX_HISTORY:]
        profile["history"] = history

    # Индикатор «печатает»
    await update.message.chat.send_action("typing")

    try:
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        system_prompt = build_system_prompt(profile, kbzhu)

        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1024,
            system=system_prompt,
            messages=history,
        )
        reply = response.content[0].text

    except anthropic.APIConnectionError:
        reply = "❌ Ошибка соединения. Попробуй ещё раз через несколько секунд."
    except anthropic.RateLimitError:
        reply = "⏳ Слишком много запросов. Подожди немного и повтори."
    except Exception as e:
        logger.error(f"Claude API error: {e}")
        reply = "❌ Что-то пошло не так. Попробуй ещё раз."

    # Добавляем ответ ИИ в историю
    history.append({"role": "assistant", "content": reply})

    await update.message.reply_text(reply, parse_mode="Markdown", reply_markup=main_keyboard())

# ──────────────────────────────────────────────
# /help
# ──────────────────────────────────────────────
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "ℹ️ *NutriBalance AI — помощь*\n\n"
        "• /start — заново заполнить анкету\n"
        "• /profile — посмотреть профиль и КБЖУ\n"
        "• /reset — очистить историю диалога\n\n"
        "Или просто напиши любой вопрос о питании!\n\n"
        "_⚠️ Бот предоставляет информацию в образовательных целях "
        "и не является медицинской рекомендацией._",
        parse_mode="Markdown",
        reply_markup=main_keyboard()
    )

# ──────────────────────────────────────────────
# /reset
# ──────────────────────────────────────────────
async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["history"] = []
    await update.message.reply_text(
        "🔄 История диалога очищена. Профиль сохранён.",
        reply_markup=main_keyboard()
    )

# ──────────────────────────────────────────────
# /profile
# ──────────────────────────────────────────────
async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_profile(update, context)

# ──────────────────────────────────────────────
# Отмена анкеты
# ──────────────────────────────────────────────
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "❌ Анкета отменена. Нажми /start чтобы начать заново.",
        reply_markup=main_keyboard()
    )
    return ConversationHandler.END

# ──────────────────────────────────────────────
# Главная функция
# ──────────────────────────────────────────────
def main():
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("❌ Переменная TELEGRAM_TOKEN не задана!")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("❌ Переменная ANTHROPIC_API_KEY не задана!")

    app = Application.builder().token(token).build()

    # ConversationHandler — анкета
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            MessageHandler(filters.Regex("^🔄 Изменить профиль$"), cmd_start),
        ],
        states={
            ASK_SEX:      [CallbackQueryHandler(ask_sex,      pattern="^sex_")],
            ASK_AGE:      [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_age)],
            ASK_HEIGHT:   [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_height)],
            ASK_WEIGHT:   [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_weight)],
            ASK_ACTIVITY: [CallbackQueryHandler(ask_activity, pattern="^act_")],
            ASK_GOAL:     [CallbackQueryHandler(ask_goal,     pattern="^goal_")],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("reset",   cmd_reset))
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("🚀 NutriBalance AI бот запущен!")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
