# -*- coding: utf-8 -*-
"""
Telegram-бот, который по названию фильма ищет данные (страна, жанр, рейтинг,
описание, постер) через TMDb API, показывает админу предпросмотр в личке,
и после подтверждения публикует красиво оформленный пост в канал.
"""

import asyncio
import logging
import os

import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# ---------- Конфигурация из переменных окружения ----------

BOT_TOKEN = os.environ.get("BOT_TOKEN")
TMDB_API_KEY = os.environ.get("TMDB_API_KEY")
CHANNEL_ID = os.environ.get("CHANNEL_ID")  # например @mychannel или -1001234567890
WATCH_LINK_URL = os.environ.get("WATCH_LINK_URL", "")  # ссылка для кнопки "Перейти к просмотру"
ADMIN_IDS = {
    int(x.strip()) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip().isdigit()
}

TMDB_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w780"

# Русские названия для самых частых стран-производителей (TMDb отдаёт страны
# только по-английски вне зависимости от параметра language)
COUNTRY_NAMES_RU = {
    "US": "США",
    "RU": "Россия",
    "GB": "Великобритания",
    "FR": "Франция",
    "DE": "Германия",
    "IT": "Италия",
    "ES": "Испания",
    "JP": "Япония",
    "KR": "Южная Корея",
    "CN": "Китай",
    "IN": "Индия",
    "CA": "Канада",
    "AU": "Австралия",
    "BR": "Бразилия",
    "MX": "Мексика",
    "SE": "Швеция",
    "NO": "Норвегия",
    "DK": "Дания",
    "FI": "Финляндия",
    "PL": "Польша",
    "UA": "Украина",
    "TR": "Турция",
    "HK": "Гонконг",
    "TH": "Таиланд",
    "NL": "Нидерланды",
    "BE": "Бельгия",
    "CH": "Швейцария",
    "AT": "Австрия",
    "IE": "Ирландия",
    "NZ": "Новая Зеландия",
    "AR": "Аргентина",
    "IL": "Израиль",
    "IS": "Исландия",
    "PT": "Португалия",
    "GR": "Греция",
    "CZ": "Чехия",
    "HU": "Венгрия",
    "RO": "Румыния",
}


def is_admin(user_id: int) -> bool:
    if not ADMIN_IDS:
        # Если ADMIN_IDS не настроен — на всякий случай запрещаем всем, чтобы
        # бот не постил в канал по команде первого встречного.
        return False
    return user_id in ADMIN_IDS


# ---------- Работа с TMDb ----------

def tmdb_search_movie(query: str):
    resp = requests.get(
        f"{TMDB_BASE}/search/movie",
        params={"api_key": TMDB_API_KEY, "query": query, "language": "ru-RU"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json().get("results", [])


def tmdb_movie_details(movie_id: int):
    resp = requests.get(
        f"{TMDB_BASE}/movie/{movie_id}",
        params={"api_key": TMDB_API_KEY, "language": "ru-RU"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def build_caption(details: dict) -> str:
    title = details.get("title") or details.get("original_title") or "Без названия"
    year = (details.get("release_date") or "----")[:4]

    countries = details.get("production_countries") or []
    if countries:
        code = countries[0].get("iso_3166_1", "")
        country = COUNTRY_NAMES_RU.get(code, countries[0].get("name", "—"))
    else:
        country = "—"

    genres = details.get("genres") or []
    genre_tag = "#" + genres[0]["name"].lower().replace(" ", "").replace("-", "") if genres else "#фильм"

    rating = details.get("vote_average")
    rating_text = f"{rating:.1f}" if rating else "—"

    runtime = details.get("runtime")
    runtime_text = f"{runtime} мин" if runtime else "—"

    overview = details.get("overview") or "Описание отсутствует."

    caption = (
        f"🎬 *{title}* ({year})\n\n"
        f"HD-фильм\n\n"
        f"🌍 Страна: {country}\n"
        f"🎭 Жанр: {genre_tag}\n"
        f"⭐ Рейтинг: {rating_text}\n"
        f"⏱ Продолжительность: {runtime_text}\n\n"
        f"📌 {overview}"
    )
    return caption


def build_poster_url(details: dict):
    path = details.get("poster_path")
    return f"{IMAGE_BASE}{path}" if path else None


# ---------- Хендлеры ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text(
            f"Привет! У этого бота ограниченный доступ.\nТвой Telegram ID: {user.id}\n"
            "Попроси владельца канала добавить его в переменную окружения ADMIN_IDS."
        )
        return
    await update.message.reply_text(
        "Привет! Просто пришли мне название фильма (можно с годом, например "
        "«Шоугёрл 2024»), и я подготовлю красивый пост для канала. "
        "Перед публикацией всегда покажу тебе предпросмотр."
    )


async def handle_movie_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("У тебя нет доступа к этому боту.")
        return

    query = update.message.text.strip()
    if not query:
        return

    status_msg = await update.message.reply_text(f"🔎 Ищу «{query}» в базе...")

    try:
        results = await asyncio.to_thread(tmdb_search_movie, query)
    except Exception as e:
        logger.error("Ошибка запроса к TMDb: %s", e)
        await status_msg.edit_text("Не получилось связаться с базой фильмов 🙁 Попробуй ещё раз позже.")
        return

    if not results:
        await status_msg.edit_text(f"Ничего не найдено по запросу «{query}». Попробуй другое название.")
        return

    if len(results) == 1:
        await show_preview(update, context, results[0]["id"], status_msg)
        return

    # Несколько вариантов — просим выбрать
    keyboard = []
    for r in results[:6]:
        title = r.get("title") or r.get("original_title") or "?"
        year = (r.get("release_date") or "----")[:4]
        keyboard.append(
            [InlineKeyboardButton(f"{title} ({year})", callback_data=f"pick:{r['id']}")]
        )
    await status_msg.edit_text(
        "Нашёл несколько вариантов, выбери нужный:", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def show_preview(update_or_query, context: ContextTypes.DEFAULT_TYPE, movie_id: int, status_msg=None):
    try:
        details = await asyncio.to_thread(tmdb_movie_details, movie_id)
    except Exception as e:
        logger.error("Ошибка получения деталей фильма: %s", e)
        if status_msg:
            await status_msg.edit_text("Не получилось загрузить детали фильма 🙁")
        return

    caption = build_caption(details)
    poster_url = build_poster_url(details)

    context.user_data["pending_post"] = {"caption": caption, "poster_url": poster_url}

    keyboard = [
        [
            InlineKeyboardButton("✅ Опубликовать", callback_data="publish"),
            InlineKeyboardButton("❌ Отмена", callback_data="cancel_post"),
        ]
    ]

    chat_id = update_or_query.effective_chat.id if hasattr(update_or_query, "effective_chat") else update_or_query.message.chat_id

    if status_msg:
        try:
            await status_msg.delete()
        except Exception:
            pass

    if poster_url:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=poster_url,
            caption=caption,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
    else:
        await context.bot.send_message(
            chat_id=chat_id,
            text=caption + "\n\n_(постер не найден)_",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )


async def pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(update.effective_user.id):
        return
    movie_id = int(query.data.split(":")[1])
    await query.edit_message_text("Загружаю детали фильма...")
    await show_preview(query, context, movie_id, status_msg=None)


async def publish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(update.effective_user.id):
        return

    pending = context.user_data.get("pending_post")
    if not pending:
        await query.edit_message_caption(caption="Пост уже не актуален, начни заново 🙂")
        return

    if not CHANNEL_ID:
        await query.message.reply_text(
            "⚠️ Не настроена переменная окружения CHANNEL_ID — не знаю, куда публиковать."
        )
        return

    keyboard = None
    if WATCH_LINK_URL:
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🍿 Перейти к просмотру", url=WATCH_LINK_URL)]]
        )

    try:
        if pending["poster_url"]:
            await context.bot.send_photo(
                chat_id=CHANNEL_ID,
                photo=pending["poster_url"],
                caption=pending["caption"],
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=keyboard,
            )
        else:
            await context.bot.send_message(
                chat_id=CHANNEL_ID,
                text=pending["caption"],
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=keyboard,
            )
    except Exception as e:
        logger.error("Ошибка публикации в канал: %s", e)
        await query.message.reply_text(
            f"Не получилось опубликовать в канал 🙁\nОшибка: {e}\n\n"
            "Проверь, что бот добавлен в канал администратором и CHANNEL_ID указан верно."
        )
        return

    context.user_data.pop("pending_post", None)

    if query.message.photo:
        await query.edit_message_caption(caption=pending["caption"] + "\n\n✅ *Опубликовано в канал!*", parse_mode=ParseMode.MARKDOWN)
    else:
        await query.edit_message_text(pending["caption"] + "\n\n✅ *Опубликовано в канал!*", parse_mode=ParseMode.MARKDOWN)


async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.pop("pending_post", None)
    if query.message.photo:
        await query.edit_message_caption(caption="❌ Публикация отменена.")
    else:
        await query.edit_message_text("❌ Публикация отменена.")


# ---------- Точка входа ----------

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Переменная окружения BOT_TOKEN не задана!")
    if not TMDB_API_KEY:
        raise RuntimeError("Переменная окружения TMDB_API_KEY не задана!")

    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(pick_callback, pattern="^pick:"))
    application.add_handler(CallbackQueryHandler(publish_callback, pattern="^publish$"))
    application.add_handler(CallbackQueryHandler(cancel_callback, pattern="^cancel_post$"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_movie_query))

    port = int(os.environ.get("PORT", "10000"))
    render_url = os.environ.get("RENDER_EXTERNAL_URL")

    if render_url:
        application.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=BOT_TOKEN,
            webhook_url=f"{render_url}/{BOT_TOKEN}",
        )
    else:
        application.run_polling()


if __name__ == "__main__":
    main()
